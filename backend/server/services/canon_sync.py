"""从 canon/*.json 同步资产到数据库索引（不是新建内容，是索引真源）。

T6 原则：canon 是内容真源，DB 只做索引。本模块**只读 canon、写索引**，
绝不反向写 canon（避免双写冲突）。

支持的 canon 文件 → 资产类型映射：
  characters.json   → character
  locations.json    → place
  items.json        → item
  foreshadow.json   → suspense
  seeds.json        → season（悬置线索，暂归 suspense 子类）
  rules.json        → concept（写作规则）
  book_spec.json    → setting（书级设定）

已知坑（2026-11-30 实测）：
- characters.json 的 syntax_ban / static / debut 等字段值是 **JSON 字符串**（双重编码）
- locations/items 的 appeared_in / acquired / state 同样是字符串
- 所以所有字段都要过一遍 maybe_json 解包
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.models import Asset, Book


def maybe_json(v: Any) -> Any:
    """canon 里很多字段是 JSON 字符串（双重编码），这里统一解包。"""
    if not isinstance(v, str):
        return v
    s = v.strip()
    if not s or s in ("None", "null", "True", "False"):
        return None if s in ("None", "null") else s == "True"
    if s[0] in "[{(" or s.startswith('"'):
        try:
            return json.loads(s)
        except (json.JSONDecodeError, ValueError):
            # 单引号形式（Python repr）：用 ast 兜底
            try:
                import ast

                return ast.literal_eval(s)
            except (ValueError, SyntaxError):
                return v
    return v


def flat(v: Any, sep: str = "；") -> str:
    """把任意结构压成可读文本（用于 summary）。"""
    v = maybe_json(v)
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return sep.join(x for x in (flat(i, sep) for i in v) if x)
    if isinstance(v, dict):
        return sep.join(f"{k}={flat(val, sep)}" for k, val in v.items() if flat(val, sep))
    return str(v)


def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


# `伏笔.md` 是唯一人源，`foreshadow.json` 只是档案构建的派生快照。
# 撤销删除 `伏笔.md` 时不能把派生快照继续当数据源，否则会生成指向已删文件的幽灵卡。
FORESHADOW_SOURCE = "canon/伏笔.md"
FORESHADOW_DERIVED = "canon/foreshadow.json"


def foreshadow_derived_is_stale(content_root: Path) -> bool:
    """派生快照是否已被标记为 stale（源文件已撤销/删除）。"""
    data = _load(Path(content_root) / FORESHADOW_DERIVED)
    return isinstance(data, dict) and bool(data.get("stale"))


def mark_foreshadow_derived_stale(content_root: Path, reason: str) -> dict:
    """把 `foreshadow.json` 标记为 stale，保留历史快照但不参与索引/档案。

    选择 A（伏笔.md 为唯一人源）：撤销删除源文件后，派生数据不能继续冒充真源。
    这里不直接删除文件，便于审计；读取侧（collect_from_canon / archive_service）
    统一跳过 stale。
    """
    p = Path(content_root) / FORESHADOW_DERIVED
    if not p.is_file():
        return {"ok": True, "changed": False, "path": FORESHADOW_DERIVED}
    raw = _load(p)
    if isinstance(raw, list):
        data: dict = {"items": raw}
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        data = {}
    data["stale"] = True
    data["stale_source"] = FORESHADOW_SOURCE
    data["stale_reason"] = reason[:300]
    data["stale_at"] = datetime.now(timezone.utc).isoformat()
    body = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    p.write_text(body, encoding="utf-8", newline="\n")
    if p.read_text(encoding="utf-8") != body:  # T3：落盘必须读回
        raise RuntimeError(f"写入后读回不一致：{p}")
    return {"ok": True, "changed": True, "path": FORESHADOW_DERIVED}


def _items_of(data: Any, key: str = "items") -> list[dict]:
    """兼容两种形态：顶层就是 list，或 {key: [...]}"""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        arr = data.get(key)
        if isinstance(arr, list):
            return [x for x in arr if isinstance(x, dict)]
        # characters.json 用 "characters"
        for k in ("characters", "seeds", "items"):
            arr = data.get(k)
            if isinstance(arr, list):
                return [x for x in arr if isinstance(x, dict)]
    return []


# `- F1｜...` / `- F1|...` / `- F1：...` / `- F1: ...` / `- F1、...` / `- F1 ...`
# 兼容全角竖线（AI 真实输出）、半角、冒号、顿号、点号和空格。
# 注意：只认行首 `- F<数字>`，不把正文里提到的 F1 当成新条目。
_FORESHADOW_LINE_RE = re.compile(r"^\s*[-*]\s*(F\d+)\b(.*)$")
_FORESHADOW_DELIM_RE = re.compile(r"^[\s\u3000｜|：:、.．·—–\-]+")


def parse_foreshadow_md(text: str) -> list[dict]:
    """把 `伏笔.md` 的列表项解析成结构化 F 条目（单一解析口径）。

    返回每项：{id, body, line}。空正文保留条目，body=""，由调用方决定怎么展示；
    绝不把 8 条 F 合并成一条“全文”。
    """
    out: list[dict] = []
    for line in text.splitlines():
        m = _FORESHADOW_LINE_RE.match(line)
        if not m:
            continue
        rest = m.group(2) or ""
        body = _FORESHADOW_DELIM_RE.sub("", rest).strip()
        out.append({"id": m.group(1), "body": body, "line": line.strip()})
    return out


_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _num(s: str) -> int:
    """解析 1 / 一 / 十二 / 二十三 这类卷号。"""
    s = (s or "").strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if "十" in s:
        left, _, right = s.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return 0


def volume_label(n: int) -> str:
    """卷号转中文（只用于 UI/提示，不参与计算）。"""
    if 1 <= n <= 10:
        return "一二三四五六七八九十"[n - 1]
    if 11 <= n < 20:
        return "十" + "一二三四五六七八九"[n - 11]
    return str(n)


def _volume_in(segment: str) -> int:
    """从一段话里取卷号：优先“第N卷”，其次“卷N”。"""
    m = re.search(r"第\s*([一二三四五六七八九十两\d]+)\s*卷", segment)
    if not m:
        m = re.search(r"卷\s*([一二三四五六七八九十两\d]+)", segment)
    return _num(m.group(1)) if m else 0


def parse_foreshadow_meta(body: str) -> dict:
    """从一条伏笔正文提取计划字段，严格区分「计划」与「已发生」。

    修复第五轮 P1：不能因为正文出现“回收”二字就判已回收。
    - 只有“已回收/已揭/已解决/已闭环”等事实表述 **且能定位实际章** 才自动判已回收；
    - “回收：卷三”“卷二末反转”是计划 → planned_recover_volume，状态计划回收；
    - “埋设：卷一” → planted_volume=1，planted_chapter=0（不硬编章号）。
    """
    s = body or ""
    planted_chapter = 0
    planted_volume = 0
    plant_seg = ""
    pm = re.search(r"埋设?\s*[：:]\s*([^。；;\n]+)", s)
    if pm:
        plant_seg = pm.group(1)
    else:
        # “第1章埋”这类没有“埋设：”前缀的写法
        pm2 = re.search(r"第\s*(\d+)\s*章[^。；;\n]{0,8}埋", s)
        if pm2:
            planted_chapter = int(pm2.group(1))
    if plant_seg:
        pch = re.search(r"第\s*(\d+)\s*章", plant_seg)
        if pch:
            planted_chapter = int(pch.group(1))
        else:
            planted_volume = _volume_in(plant_seg)

    plan_seg = ""
    pm = re.search(r"(?:回收|揭示|解决|闭环)\s*[：:]\s*([^。；;\n]+)", s)
    if pm:
        plan_seg = pm.group(1)
    else:
        pm = re.search(
            r"(?:计划|预计|拟)\s*(?:在)?\s*(第?\s*[一二三四五六七八九十两\d]+\s*卷|第\s*\d+\s*章)[^。；;\n]*",
            s,
        )
        if pm:
            plan_seg = pm.group(0)
    planned_volume = _volume_in(plan_seg) if plan_seg else 0
    planned_chapter = 0
    if plan_seg:
        rch = re.search(r"第\s*(\d+)\s*章", plan_seg)
        if rch:
            planned_chapter = int(rch.group(1))
    if not plan_seg:
        # “第3章揭归属”这类没有“回收：”前缀的写法。
        # 不能把“第1章埋，第3章揭”里的第一个章号当成回收章：中间不允许再出现“第N章”。
        rch = re.search(
            r"第\s*(\d+)\s*章(?:(?!第\s*\d+\s*章)[^。；;\n]){0,12}(?:回收|揭|解决|闭环)",
            s,
        )
        if rch:
            planned_chapter = int(rch.group(1))
    # “第三卷回收”这类卷在前、动作在后的写法
    if not planned_volume:
        vm = re.search(r"第?\s*([一二三四五六七八九十两\d]+)\s*卷[^。；;\n]{0,12}(?:回收|揭|解决|闭环)", s)
        if vm:
            planned_volume = _num(vm.group(1))

    factual = re.search(r"(已回收|已揭|已解决|已闭环|已揭示)", s)
    status = ""
    sm = re.search(r"状态\s*[：:]\s*([^\s，,；;。]+)", s)
    if sm:
        raw = sm.group(1)
        if "计划" in raw:
            status = "计划回收"
        elif "已回收" in raw or "已揭" in raw or "已解决" in raw:
            status = "已回收"
        elif "待" in raw:
            status = "待回收"
    if not status:
        if factual and (planned_chapter or re.search(r"第\s*\d+\s*章", s)):
            status = "已回收"
        elif plan_seg and (planned_volume or planned_chapter):
            status = "计划回收"
        else:
            status = "待回收"

    return {
        "planted_chapter": planted_chapter,
        "planted_volume": planted_volume,
        "planned_recover_chapter": planned_chapter,
        "planned_recover_volume": planned_volume,
        "status": status,
    }


def foreshadow_status_text(meta: dict) -> str:
    """给卡片/装配用的一行状态：例「状态：计划回收 · 计划卷三」。"""
    st = meta.get("status") or "待回收"
    vol = int(meta.get("planned_recover_volume") or 0)
    ch = int(meta.get("planned_recover_chapter") or 0)
    bits = [f"状态：{st}"]
    if vol:
        bits.append(f"计划卷{volume_label(vol)}")
    elif ch:
        bits.append(f"计划第{ch}章")
    return " · ".join(bits)


def _asset_row(book_id: str, kind: str, name: str, rel: str, summary: str, extra: dict | None = None) -> dict:
    return {
        "book_id": book_id,
        "kind": kind,
        "name": name,
        "rel_path": rel,
        "summary": summary[:900],
        "hidden_from_ai": bool((extra or {}).get("hidden_from_ai", False)),
        "reveal_volume": int((extra or {}).get("reveal_volume", 0) or 0),
    }


def collect_from_canon(content_root: Path) -> list[dict]:
    """扫描 canon 目录，产出待入库的资产行（纯函数，不碰 DB）。"""
    canon = content_root / "canon"
    rows: list[dict] = []
    if not canon.is_dir():
        return rows

    # ① 角色
    data = _load(canon / "characters.json")
    for c in _items_of(data):
        nm = str(c.get("id") or c.get("name") or "").strip()
        if not nm:
            continue
        bits = []
        if c.get("tier"):
            bits.append(f"{c['tier']} 级")
        if c.get("span"):
            bits.append(f"出场 span {c['span']}")
        voice = flat(c.get("voice"))
        if voice:
            bits.append(f"声纹：{voice}")
        trig = flat(c.get("trigger"))
        if trig:
            bits.append(f"触发：{trig}")
        st = maybe_json(c.get("static"))
        if isinstance(st, dict):
            desire = flat(st.get("core_desire"))
            if desire:
                bits.append(f"核心欲望：{desire}")
        rows.append(_asset_row("", "character", nm, "canon/characters.json", "｜".join(bits)))

    # ② 地点
    data = _load(canon / "locations.json")
    for it in _items_of(data):
        nm = str(it.get("name") or "").strip()
        if not nm:
            continue
        bits = [flat(it.get("type")), flat(it.get("description"))]
        appeared = maybe_json(it.get("appeared_in"))
        if appeared:
            bits.append("出现于：" + flat(appeared, "、"))
        rows.append(_asset_row("", "place", nm, "canon/locations.json", "｜".join(x for x in bits if x)))

    # ③ 物品
    data = _load(canon / "items.json")
    for it in _items_of(data):
        nm = str(it.get("name") or "").strip()
        if not nm:
            continue
        bits = [flat(it.get("kind")), ("持有：" + flat(it.get("owner"))) if it.get("owner") else ""]
        aliases = maybe_json(it.get("aliases"))
        if aliases:
            bits.append("别名：" + flat(aliases, "、"))
        state = maybe_json(it.get("state"))
        if state:
            bits.append("状态：" + flat(state))
        rows.append(_asset_row("", "item", nm, "canon/items.json", "｜".join(x for x in bits if x)))

    # ④ 悬念/伏笔：`伏笔.md` 是唯一人源；`foreshadow.json` 只是档案构建的
    #    派生快照。源文件存在时绝不回退 json（否则删/清空源文件后卡片复活）；
    #    源文件不存在且快照未 stale 时，才兼容只有结构化 json 的旧书。
    md_fores: list[dict] = []
    fore_md_p = canon / "伏笔.md"
    fore_md_exists = fore_md_p.is_file()
    if fore_md_exists:
        md_fores = parse_foreshadow_md(fore_md_p.read_text(encoding="utf-8", errors="replace"))

    data = _load(canon / "foreshadow.json")
    fore_json_stale = isinstance(data, dict) and bool(data.get("stale"))
    json_items = [] if fore_json_stale else [
        x for x in _items_of(data) if str(x.get("id") or x.get("name") or "").strip()
    ]
    if fore_md_exists:
        for it in md_fores:
            # 卡片必须显示与 foreshadow.json 一致的状态，不能只给原始正文
            # （第五轮 8 张卡全部看起来像“已回收”的根因之一）。
            meta = parse_foreshadow_meta(it["body"])
            summary = f"{foreshadow_status_text(meta)}｜{it['body'] or '（正文为空）'}"
            rows.append(_asset_row("", "suspense", f"伏笔：{it['id']}",
                                   "canon/伏笔.md", summary))
    else:
        for it in json_items:
            nm = str(it.get("id") or it.get("name") or "").strip()
            content = flat(it.get("content") or it.get("summary") or it.get("desc"))
            kind = flat(it.get("type") or it.get("kind"))
            bits = []
            meta = {
                "status": flat(it.get("status")) or "待回收",
                "planted_chapter": it.get("planted_chapter") or 0,
                "planted_volume": it.get("planted_volume") or 0,
                "planned_recover_chapter": it.get("planned_recover_chapter") or it.get("recover_chapter") or 0,
                "planned_recover_volume": it.get("planned_recover_volume") or 0,
            }
            bits.append(foreshadow_status_text(meta))
            if kind:
                bits.append("类型：" + kind)
            if content:
                bits.append(content)
            planted = it.get("planted_chapter")
            recover = it.get("planned_recover_chapter") or it.get("recover_chapter")
            if planted:
                bits.append(f"埋于第{flat(planted)}章")
            if recover:
                bits.append(f"回收第{flat(recover)}章")
            rows.append(_asset_row("", "suspense", nm, "canon/foreshadow.json", "｜".join(x for x in bits if x)))

    # ⑤ seeds（悬置线索）
    data = _load(canon / "seeds.json")
    for it in _items_of(data):
        nm = str(it.get("id") or "").strip()
        if not nm:
            continue
        topic = flat(it.get("topic"))
        poss = maybe_json(it.get("possibilities"))
        bits = [topic]
        if poss:
            bits.append("可能：" + flat(poss, "、"))
        note = flat(it.get("note"))
        if note:
            bits.append(note)
        rows.append(_asset_row("", "suspense", nm, "canon/seeds.json", "｜".join(x for x in bits if x)))

    # ⑥ 成册的 md 真源（人物声音硬约束 / 口径表 等）→ setting
    for md_name, kind, label in [
        ("人物声音硬约束_v3.md", "concept", "人物声音硬约束"),
        ("口径表.md", "concept", "口径表"),
        ("clock.md", "concept", "时间锚"),
    ]:
        p = canon / md_name
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="replace")
            rows.append(_asset_row("", kind, label, f"canon/{md_name}", txt[:600].replace("\n", " ")))

    # ⑦ 0→1 会话写入的两本分类 canon md（设定/角色）→ 分类卡
    #    文件是唯一真源；这里只解析成索引，不改文件。名字加“类别：”前缀，
    #    避免与 characters.json 等同名条目撞 (kind, name) 键。
    #    伏笔.md 已在 ④ 按 F 行单独处理，不能再走这里生成“全文”卡。
    for md_name, kind, prefix in [
        ("设定.md", "setting", "设定"),
        ("角色.md", "character", "角色"),
    ]:
        p = canon / md_name
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for name, summary in _parse_canon_md(txt, kind):
            rows.append(_asset_row("", kind, f"{prefix}：{name}", f"canon/{md_name}", summary))

    return rows


def _parse_canon_md(text: str, kind: str) -> list[tuple[str, str]]:
    """把自由文本 canon md 拆成卡片索引（只读，不写回）。

    - 角色/设定：按 `## 标题` 段落拆，段首正文作简述。
    - 伏笔：按 `- F1 …` 列表项拆，整条作简述。
    解析不出结构时退化成一个“全文”卡，保证文件不会在界面上消失。
    """
    out: list[tuple[str, str]] = []
    if kind == "suspense":
        for it in parse_foreshadow_md(text):
            out.append((it["id"], (it["body"] or it["line"])[:600]))
        if not out:
            body = " ".join(x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#"))
            if body:
                out.append(("全文", body[:600]))
        return out

    current = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if current:
                out.append((current, _md_summary(buf)))
            current = re.sub(r"（[^）]*）$", "", m.group(1).strip())
            buf = []
        elif current:
            buf.append(line)
    if current:
        out.append((current, _md_summary(buf)))
    if not out:
        body = " ".join(x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#"))
        if body:
            out.append(("全文", body[:600]))
    return out


def _md_summary(lines: list[str]) -> str:
    for line in lines:
        s = line.strip()
        s = re.sub(r"^(?:[-*]|\d+[.、)]|[一二三四五六七八九十]+[、.])\s*", "", s)
        s = re.sub(r"\*\*|__|`", "", s)
        if s:
            return s[:600]
    return ""


async def sync_assets(session: AsyncSession, book: Book) -> dict:
    """把 canon 索引进 DB（幂等：按 book_id+kind+name 更新或插入）。"""
    content_root = Path(book.content_root)
    rows = collect_from_canon(content_root)
    for r in rows:
        r["book_id"] = book.id

    existing = (
        await session.execute(select(Asset).where(Asset.book_id == book.id))
    ).scalars().all()
    index = {(a.kind, a.name): a for a in existing}
    row_keys = {(r["kind"], r["name"]) for r in rows}

    # 共享 canon md 的索引必须跟着文件走：旧版本可能建过“伏笔：全文”，
    # 或某个 ## 段已被删。只清这三份托管文件的陈旧行，不动用户自建资产。
    managed_paths = {"canon/设定.md", "canon/角色.md", "canon/伏笔.md"}
    stale = [a for a in existing
             if a.rel_path in managed_paths and (a.kind, a.name) not in row_keys]

    # `伏笔.md` 存在（哪怕 0 条 F）时，旧同步留下的 `canon/foreshadow.json`
    # 派生卡必须全部清掉；快照已 stale 时同样清掉。保证 suspense 卡数只由人源决定。
    fore_md = content_root / "canon" / "伏笔.md"
    fore_md_exists = fore_md.is_file()
    if fore_md_exists or foreshadow_derived_is_stale(content_root):
        stale.extend(a for a in existing
                     if a.rel_path == FORESHADOW_DERIVED
                     and a.kind == "suspense"
                     and a not in stale)

    for a in stale:
        await session.delete(a)

    created = updated = unchanged = 0
    for r in rows:
        key = (r["kind"], r["name"])
        cur = index.get(key)
        if cur is None:
            session.add(Asset(**r))
            created += 1
        else:
            changed = (
                cur.summary != r["summary"]
                or cur.rel_path != r["rel_path"]
                or cur.hidden_from_ai != r["hidden_from_ai"]
                or cur.reveal_volume != r["reveal_volume"]
            )
            if changed:
                cur.summary = r["summary"]
                cur.rel_path = r["rel_path"]
                cur.hidden_from_ai = r["hidden_from_ai"]
                cur.reveal_volume = r["reveal_volume"]
                updated += 1
            else:
                unchanged += 1

    await session.commit()

    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1

    return {
        "ok": True,
        "scanned": len(rows),
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "stale_removed": len(stale),
        "counts": counts,
    }
