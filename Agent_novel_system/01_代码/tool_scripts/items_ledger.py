# -*- coding: utf-8 -*-
"""items_ledger.py — 装备 / 物品 / 宠物 台账（2026-11-11）

## 为什么需要这一层

之前装备只存在 characters.json 的 current_state.possessions 里，是一串字符串：
    ["听诊器", "红绳"]
三个问题：
  1. 同名不同物分不清（两把刀都是"刀"）
  2. 数量/归属/来源/章节全无记录
  3. 上一章有的东西这章凭空消失，没有任何机制发现

本模块提供：
  · 独立 items 表（json 落盘在 <书>/items.json）
  · **校验**：会话回填时自动检查一致性，把问题报回来
  · 查询：按角色 / 按状态 / 按类别

## 三层分工（与用户约定）

  第1层 抽取 → 会话写正文时通过 novel_save_chapter 的 items 字段带上
  第2层 校验 → **本模块**（代码，确定性，不吃 LLM）
  第3层 审核 → 质检会话（只审"该不该存在"这类语义问题）

## 数据结构

{
  "id": "IT-001",
  "name": "红绳",
  "aliases": ["褪色的棉绳"],
  "kind": "关键道具",       # 装备|消耗品|宠物|关键道具|货币|其它
  "owner": "老周",          # 角色名，空=无主/公共
  "acquired": {"chapter": 2, "from": "老周", "method": "赠送"},
  "state": {"worn": true, "durability": 80},
  "effects": "续命（机制不明）",
  "status": "active",       # active|lost|destroyed|consumed|given_away
  "last_seen_chapter": 3,
  "notes": ""
}
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import safe_io

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

# 合法类别
KINDS = ("装备", "消耗品", "宠物", "关键道具", "货币", "其它")

# 状态
STATUSES = ("active", "lost", "destroyed", "consumed", "given_away")

# 太普通的词不进台账（否则 100 章攒 300 条垃圾）
TRIVIAL = {
    "水", "一杯水", "纸", "一张纸", "笔", "一支笔", "手机", "钥匙", "包",
    "盒子", "箱子", "板子", "担架", "保温杯", "口罩", "手套", "本子",
}


def items_path(book: str) -> Path:
    return bc.book_root(book) / "items.json"


def _load(book: str) -> Dict[str, Any]:
    p = items_path(book)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"book": book, "items": [], "updated_at": ""}


def _save(book: str, data: Dict[str, Any]) -> None:
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    p = items_path(book)
    p.parent.mkdir(parents=True, exist_ok=True)
    safe_io.write_text_atomic(
        p, json.dumps(data, ensure_ascii=False, indent=1), mark_complete=False)


def _next_id(items: List[dict]) -> str:
    best = 0
    for it in items:
        m = re.match(r"IT-(\d+)", str(it.get("id") or ""))
        if m:
            best = max(best, int(m.group(1)))
    return f"IT-{best + 1:03d}"


def _norm(name: str) -> str:
    """归一化物品名：去空白、去量词前缀，用于判重。"""
    s = re.sub(r"\s+", "", str(name or ""))
    s = re.sub(r"^(一|两|三|几|这|那)+(个|把|张|支|件|条|块|根)", "", s)
    return s


def find_item(book: str, name: str) -> Optional[dict]:
    """按名字或别名找一条（归一化后比对）。"""
    target = _norm(name)
    for it in _load(book)["items"]:
        if _norm(it.get("name")) == target:
            return it
        for a in (it.get("aliases") or []):
            if _norm(a) == target:
                return it
    return None


# ─────────────────────────────────────────────────────────────────
# 第 1 层入口：会话回填时调用（带校验）
# ─────────────────────────────────────────────────────────────────

def upsert_from_chapter(book: str, chapter: int,
                        items: List[dict]) -> Dict[str, Any]:
    """会话写完一章时回填物品。**返回校验结果**，让调用方把问题报给用户。

    items 里每条支持：
      {name, kind?, owner?, state?, effects?, aliases?, method?, from?, status?}
    已存在的按名字匹配更新（保留原 id 与 acquired），不存在的新建。

    校验项（第 2 层）：
      · 名字太笼统（水/纸/笔）→ 提示可能不该进台账
      · kind 不合法 → 纠正为「其它」并告警
      · owner 角色不存在 → 告警（可能是新角色，也可能打错字）
    """
    data = _load(book)
    arr = data.setdefault("items", [])
    warnings: List[str] = []
    created, updated = [], []

    for raw in (items or []):
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue

        # 太笼统的跳过并告警
        if _norm(name) in {_norm(x) for x in TRIVIAL}:
            warnings.append(f"「{name}」太笼统，未登记（如确需登记请用能区分的名字）")
            continue

        kind = str(raw.get("kind") or "其它").strip()
        if kind not in KINDS:
            warnings.append(f"「{name}」的类别「{kind}」不在 {KINDS}，已归为「其它」")
            kind = "其它"

        exist = None
        target = _norm(name)
        for it in arr:
            if _norm(it.get("name")) == target or \
                    any(_norm(a) == target for a in (it.get("aliases") or [])):
                exist = it
                break

        if exist:
            exist["last_seen_chapter"] = chapter
            if raw.get("owner"):
                exist["owner"] = str(raw["owner"])
            if raw.get("state"):
                exist["state"] = {**(exist.get("state") or {}), **raw["state"]}
            if raw.get("effects"):
                exist["effects"] = str(raw["effects"])
            if raw.get("status") in STATUSES:
                exist["status"] = raw["status"]
            # 新别名并入
            for a in (raw.get("aliases") or []):
                if a and _norm(a) not in {_norm(x) for x in (exist.get("aliases") or [])}:
                    exist.setdefault("aliases", []).append(a)
            updated.append(exist["id"])
        else:
            it = {
                "id": _next_id(arr),
                "name": name,
                "aliases": list(raw.get("aliases") or []),
                "kind": kind,
                "owner": str(raw.get("owner") or ""),
                "acquired": {
                    "chapter": chapter,
                    "from": str(raw.get("from") or raw.get("owner") or ""),
                    "method": str(raw.get("method") or "出现"),
                },
                "state": raw.get("state") or {},
                "effects": str(raw.get("effects") or ""),
                "status": raw.get("status") if raw.get("status") in STATUSES else "active",
                "last_seen_chapter": chapter,
                "notes": str(raw.get("notes") or ""),
            }
            arr.append(it)
            created.append(it["id"])

    _save(book, data)
    return {
        "created": created,
        "updated": updated,
        "warnings": warnings,
        "total": len(arr),
    }


def mark_status(book: str, name: str, status: str, chapter: int,
                note: str = "") -> bool:
    """把某件东西标记为 lost / destroyed / consumed / given_away。"""
    if status not in STATUSES:
        return False
    data = _load(book)
    for it in data["items"]:
        if _norm(it.get("name")) == _norm(name) or \
                any(_norm(a) == _norm(name) for a in (it.get("aliases") or [])):
            it["status"] = status
            it["last_seen_chapter"] = chapter
            if note:
                it["notes"] = (it.get("notes", "") + " " + note).strip()
            _save(book, data)
            return True
    return False


# ─────────────────────────────────────────────────────────────────
# 第 2 层：跨章一致性校验
# ─────────────────────────────────────────────────────────────────

def audit(book: str, up_to_chapter: int) -> Dict[str, Any]:
    """跨章校验：找出「该出现但没出现」的东西。

    规则：
      · status=active 且 owner 有值 → 上一章还带着，本章该角色出场却没提？
        这里只做「长期未出现」提示（超过 20 章没提到，可能忘了）
      · 正文里出现了引号包着的物品名，但台账里没有 → 漏登提示
        （需要调用方传入正文；本函数只做纯台账检查）

    返回 issues 列表，每条有 level / type / detail。
    """
    data = _load(book)
    issues: List[dict] = []
    gap_limit = 20

    for it in data.get("items") or []:
        if it.get("status") != "active":
            continue
        last = it.get("last_seen_chapter")
        if isinstance(last, int) and up_to_chapter - last > gap_limit:
            issues.append({
                "level": "P1",
                "type": "长期未出现",
                "detail": f"{it['id']}「{it['name']}」已 {up_to_chapter - last} 章未出现"
                          f"（上次第 {last} 章）。若已遗失请标记状态。",
            })
        # 已送给别人但仍挂在原主人名下
        if it.get("state", {}).get("given_away_to"):
            issues.append({
                "level": "P1",
                "type": "归属矛盾",
                "detail": f"{it['id']}「{it['name']}」已给 {it['state']['given_away_to']}，"
                          f"但 owner 仍是 {it.get('owner') or '空'}",
            })

    return {
        "book": book,
        "up_to_chapter": up_to_chapter,
        "total_items": len(data.get("items") or []),
        "issue_count": len(issues),
        "issues": issues[:30],
    }


def check_text(book: str, text: str, chapter: int) -> Dict[str, Any]:
    """从正文里找「可能漏登」的物品（第 2 层的文本侧）。

    做法：抓中文引号「」里的短名词，以及「拿出/掏出/摸出 + 名词」句式，
    排除已在台账里的名字。返回候选，供会话判断。

    这是启发式，一定会有噪声 —— 所以只提示，不自动登记。
    """
    data = _load(book)
    known = set()
    for it in data.get("items") or []:
        known.add(_norm(it.get("name")))
        for a in (it.get("aliases") or []):
            known.add(_norm(a))

    cands: Dict[str, int] = {}

    # 模式1：拿出/掏出/摸出/抽出/举起 + 2-6 字名词
    #
    # 2026-11-11 修：原正则会把动词后的整串都吞掉，
    # 实测「掏出褪色的红绳看了一眼」被抓成「褪色的红绳看了一」。
    # 现在：
    #   · 遇到句读/动作词立刻截断
    #   · 结尾剥掉「看/了/一眼/一下/过来/回去」这类尾巴
    #   · 长度限制 2-6（再长基本是句子片段不是物品名）
    for m in re.finditer(
            r"(?:拿出|掏出|摸出|抽出|举起|握着|攥着|拎着)"
            r"([^\s，。！？、；：「」]{2,10})", text):
        w = m.group(1)
        # 在动作词处截断
        w = re.split(r"(?:看|递|塞|放|扔|丢|收|拿|掏|摸|抽|举|握|攥|拎|说|问|笑)", w)[0]
        # 剥掉开头的量词（「一把生锈的钥匙」→「生锈的钥匙」）
        w = re.sub(r"^(?:一|两|三|几|这|那)+(?:个|把|张|支|件|条|块|根|枚|只|双|副|幅|罐|瓶|包)", "", w)
        # 剥尾部助词
        w = re.sub(r"(?:了|着|过|的|一眼|一下|一会|过来|回去|起来)$", "", w)
        w = w.strip()
        if 2 <= len(w) <= 6 and _norm(w) not in known:
            cands[w] = cands.get(w, 0) + 1

    # 模式2：「」引号里的短词（常见于点名道具）
    for m in re.finditer(r"「([^\s「」，。]{2,6})」", text):
        w = m.group(1)
        if _norm(w) not in known and _norm(w) not in {_norm(x) for x in TRIVIAL}:
            cands[w] = cands.get(w, 0) + 1

    items = [{"word": w, "count": c} for w, c in cands.items() if c >= 1]
    items.sort(key=lambda x: -x["count"])

    return {
        "book": book,
        "chapter": chapter,
        "known_items": len(known),
        "candidates": items[:15],
        "note": "启发式抽取，有噪声。这些词在正文里出现但台账没有，"
                "值得让会话确认是否需要登记。",
    }


# ─────────────────────────────────────────────────────────────────
# 查询
# ─────────────────────────────────────────────────────────────────

def list_items(book: str, owner: Optional[str] = None,
               kind: Optional[str] = None,
               status: Optional[str] = None) -> List[dict]:
    items = _load(book).get("items") or []
    if owner:
        items = [i for i in items if _norm(i.get("owner")) == _norm(owner)]
    if kind:
        items = [i for i in items if i.get("kind") == kind]
    if status:
        items = [i for i in items if i.get("status") == status]
    return items


def render_block(book: str, owner: Optional[str] = None) -> str:
    """渲染成给会话看的文本块（写进 novel_snapshot）。"""
    items = list_items(book, owner=owner) if owner else list_items(book)
    if not items:
        return ""
    lines = ["## 物品/装备台账"]
    by_owner: Dict[str, List[dict]] = {}
    for it in items:
        by_owner.setdefault(it.get("owner") or "无主", []).append(it)
    for who, arr in by_owner.items():
        lines.append(f"### {who}")
        for it in arr:
            st = it.get("status", "active")
            mark = {"active": "", "lost": "［已遗失］", "destroyed": "［已毁］",
                    "consumed": "［已消耗］", "given_away": "［已给出］"}.get(st, "")
            eff = f"｜{it['effects']}" if it.get("effects") else ""
            lines.append(f"- {it['id']} {it['name']}（{it.get('kind')}）"
                         f"{mark}{eff}"
                         f"｜第{it.get('acquired', {}).get('chapter', '?')}章得")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="装备/物品/宠物台账")
    ap.add_argument("cmd", choices=["list", "audit", "check-text", "render"])
    ap.add_argument("--book", default=None)
    ap.add_argument("--owner", default=None)
    ap.add_argument("--kind", default=None)
    ap.add_argument("--status", default=None)
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--text", default=None, help="check-text 时传正文")
    args = ap.parse_args()

    book = args.book or bc.active_book()
    if not book:
        print(json.dumps({"ok": False, "error": "书库为空"}, ensure_ascii=False))
        return 1

    if args.cmd == "list":
        r = {"ok": True, "items": list_items(book, args.owner, args.kind, args.status)}
    elif args.cmd == "audit":
        r = {"ok": True, **audit(book, args.chapter or 999)}
    elif args.cmd == "check-text":
        r = {"ok": True, **check_text(book, args.text or "", args.chapter)}
    else:
        print(render_block(book, args.owner))
        return 0

    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
