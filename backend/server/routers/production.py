"""生产：上下文装配 / 生成触发 / 草稿管理。

核心能力（对齐 ainovel-cli 的 novel_context）：
- GET  /books/{id}/chapters/{n}/context  装配这一章要喂给 AI 的全部材料
- POST /books/{id}/chapters/{n}/draft    生成草稿（写文件，待审）
- GET  /books/{id}/drafts                草稿列表
- POST /books/{id}/drafts/{name}/adopt   采纳草稿进正文

原则：
- 装配是**确定性代码**算出来的（T1：不靠 AI 自觉记得读什么）
- 明确标出哪些件缺失、字节数、是否超预算
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Asset, Book, Chapter, User
from lib.path_safety import safe_join
from server.auth import get_current_user
from server.prompting.registry import get_prompt
from server.services.canon_sync import foreshadow_status_text

router = APIRouter()
_log = logging.getLogger("novel.review")

# 装配预算（字节）。超出要显式告警，不静默截断。
DEFAULT_BUDGET = 32000


class DraftIn(BaseModel):
    instruction: str = Field(default="", max_length=4000)
    model: str = Field(default="", max_length=120)


# ---------- 写入权限隔离（2026-12-09 新增，缺口 #3）----------
# 马良的做法：每个 workflow 节点声明 can_write 白名单，越界系统级拒绝。
# 墨案的现实：模型不直接写盘（repair/expand 只返回文本，统一由 adopt_draft 写
# chapters/第NN章.md），所以"越界写文件"这条风险不存在。
# 但存在另一个等价风险：**修复时顺手改了设定**——正文改对了，却与 canon 冲突了。
# 所以这里守的是「生成前后 canon/outlines 不许被改动」，用快照比对实现。
_CANON_GUARD_DIRS = ("canon", "outlines", "bible", "materials")


def _snapshot_canon(root: Path) -> dict[str, str]:
    """给 canon / outlines / bible / materials 拍内容快照（sha1），用于生成前后比对。"""
    import hashlib
    snap: dict[str, str] = {}
    for d in _CANON_GUARD_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            try:
                rel = str(f.relative_to(root)).replace("\\", "/")
                snap[rel] = hashlib.sha1(f.read_bytes()).hexdigest()
            except OSError:
                continue
    return snap


def _diff_canon(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """对比两次快照，返回被改动的文件清单（含新增/删除/修改）。"""
    changed = []
    for k, v in after.items():
        if before.get(k) != v:
            changed.append(("新增" if k not in before else "修改") + f"：{k}")
    for k in before:
        if k not in after:
            changed.append(f"删除：{k}")
    return changed


def _measure_prose(text: str) -> dict:
    """量一段正文的写法指纹（句长/段长/对白占比/标点习惯）。

    用途两处：
    1. 前文样本量化（#12）——从已写章节量出来喂给下一章写手；
    2. 文风漂移检测（#14）——新章 vs 前文均值的差。
    """
    import re as _re

    body = _re.sub(r"^---\n.*?\n---\n", "", text or "", flags=_re.S)

    def han(x: str) -> int:
        return len(_re.findall(r"[\u4e00-\u9fff]", x))

    total = han(body)
    if total < 100:
        return {}

    # 句子：按中文句末标点切
    sents = [s.strip() for s in _re.split(r"[。！？…]", body) if han(s) > 0]
    slens = sorted(han(s) for s in sents)
    # 段落
    paras = [x.strip() for x in body.split("\n") if x.strip()]
    plens = sorted(han(x) for x in paras if han(x) > 0)
    # 对白
    quotes = _re.findall(r"[“「]([^”」]{1,400})[”」]", body)
    dlg = sum(han(q) for q in quotes)

    def med(a):
        return a[len(a) // 2] if a else 0

    return {
        "han": total,
        "sent_median": med(slens),
        "sent_p90": slens[int(len(slens) * 0.9)] if slens else 0,
        "para_median": med(plens),
        "para_longest": plens[-1] if plens else 0,
        "dialogue_ratio": round(dlg / total * 100, 1),
        "dialogue_han": dlg,
        "exclamation": body.count("！") + body.count("!"),
        "dash": body.count("——"),
    }


def _prev_prose_fingerprint(root: Path, before_chapter: int) -> tuple[str, dict]:
    """取第 before_chapter 章之前所有已写章节的写法指纹（均值）。

    返回 (给写手看的文本, 原始 dict)。没有前文时返回 ("", {})。
    """
    chap_dir = root / "chapters"
    if not chap_dir.is_dir():
        return "", {}
    rows = []
    for f in sorted(chap_dir.glob("第*章.md")):
        m = re.search(r"第(\d+)章", f.name)
        if not m:
            continue
        if int(m.group(1)) >= before_chapter:
            continue
        fp = _measure_prose(_read(f))
        if fp:
            rows.append(fp)
    if not rows:
        return "", {}

    n = len(rows)
    avg = {k: sum(r[k] for r in rows) / n for k in
           ("sent_median", "sent_p90", "para_median", "para_longest", "dialogue_ratio", "exclamation", "dash")}
    txt = "\n".join([
        f"## 你的前文样本（已写 {n} 章实测，按这个区间写）",
        f"- 句长中位 **{avg['sent_median']:.0f} 字**（第 90 百分位 {avg['sent_p90']:.0f} 字）",
        f"- 段长中位 **{avg['para_median']:.0f} 字**，最长段 {avg['para_longest']:.0f} 字",
        f"- 对白占比 **{avg['dialogue_ratio']:.1f}%**",
        f"- 感叹号每章 {avg['exclamation']:.1f} 个；破折号每章 {avg['dash']:.1f} 个",
        "",
        "> 这是你自己写出来的手感。**新章要贴着这个区间写**；"
        "偏离太多读者会觉得换了个人在写。",
    ])
    return txt, avg


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _current_volume(root: Path, chapter: int) -> int:
    """按 book.json 的 chapters_per_volume 算当前卷；缺文件按 100 章一卷。

    2026-12-08：装配要按章取对应卷纲/卷弧，不能再固定读第 1 卷。
    """
    meta = _read(root / "outlines" / "00_元数据" / "book.json")
    cpv = 0
    if meta.strip():
        try:
            data = json.loads(meta)
            cpv = int(data.get("chapters_per_volume") or 0)
        except Exception:  # noqa: BLE001
            cpv = 0
    if cpv <= 0:
        cpv = 100
    return max(1, (int(chapter) - 1) // cpv + 1)


def _flat(v: object) -> str:
    """把 str / list / dict 统一压成一行文本（characters.json 的 voice 可能是 list）。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return "；".join(_flat(x) for x in v if x is not None).strip()
    if isinstance(v, dict):
        return "；".join(f"{k}={_flat(val)}" for k, val in v.items() if _flat(val)).strip()
    return str(v).strip()


def _part(label: str, source: str, text: str, optional: bool = False) -> dict:
    """装配件：统一结构，明确 bytes/缺失/预览。

    optional=True 的件（文风基准/口径表）新书可能没有，必须标“未配置”，
    不能混进 required missing；有文件时照样计入 bytes。
    """
    empty = not text.strip()
    return {
        "label": label,
        "source": source,
        "bytes": len(text.encode("utf-8")),
        "missing": empty and not optional,
        "optional": optional,
        "optional_missing": empty and optional,
        "preview": text[:280],
        "text": text,
    }


def _md_sections(text: str) -> dict[str, str]:
    """按 `## 标题` 切段，标题去尾部括号注释。"""
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = re.sub(r"（[^）]*）$", "", m.group(1).strip())
            buf = []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def _cast_descriptions(text: str) -> dict[str, str]:
    """从 chapter_cast 表格取「角色 → 本章作用」，用于 characters.json 缺失时兜底。"""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|\s*[A-Z]\s*\|\s*([^|]*)\|", line)
        if m:
            nm = m.group(1).strip()
            if nm and nm not in ("角色", "---"):
                out[nm] = m.group(2).strip()
    return out


def _voice_from_description(desc: str) -> str:
    """从角色卡里取“说话的规矩”；没有独立声纹字段时，至少给可追溯的人物口径。"""
    if not desc.strip():
        return ""
    parts = [p.strip() for p in re.split(r"[。；;]", desc) if p.strip()]
    strong = re.compile(r"说话|口音|语气|口头|抢话|下断语|沉默|不接|耳背|哼|戒备|笑|腔|骂")
    hits = [p for p in parts if strong.search(p)]
    return "；".join(hits[:3])[:260] if hits else desc.strip()[:180]


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


@router.get("/{book_id}/chapters/{number}/context")
async def assemble_context(
    book_id: str,
    number: int,
    budget: int = DEFAULT_BUDGET,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """装配写第 N 章需要注入的全部材料（确定性计算，非 AI 决定）。"""
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    parts: list[dict] = []

    # ① 章纲卡（写手指令）
    card_path = root / "outlines" / "02_章纲卡" / f"第{number:02d}章.md"
    parts.append(_part("章纲卡（写手指令）", f"outlines/02_章纲卡/第{number:02d}章.md", _read(card_path)))

    # ② 上一章状态（衔接）
    prev = ""
    prev_source = "canon/chapter_continuity.json"
    if number > 1:
        cont = _read(root / "canon" / "chapter_continuity.json")
        if cont:
            try:
                data = json.loads(cont)
                ch = (data.get("chapters") or {}).get(str(number - 1)) or {}
                if ch:
                    bits = []
                    if ch.get("start") or ch.get("end"):
                        bits.append(f"时间：{ch.get('start', '?')} → {ch.get('end', '?')}")
                    if ch.get("main_place"):
                        bits.append(f"主场景：{ch['main_place']}")
                    if ch.get("places"):
                        bits.append("涉及地点：" + "、".join(map(str, ch["places"])))
                    if ch.get("cast"):
                        bits.append("出场：" + "、".join(map(str, ch["cast"])))
                    if ch.get("summary"):
                        bits.append("摘要：" + str(ch["summary"]))
                    prev = "\n".join(bits)
            except json.JSONDecodeError:
                prev = ""
        # 0→1 生成早期档案还没整理时，continuity 可能不存在；
        # 退到上一章正文开头（真文本，不编摘要），保证“衔接”不是空的。
        if not prev:
            prev_md = _read(root / "chapters" / f"第{number - 1:02d}章.md")
            if prev_md.strip():
                head = re.sub(r"\s+", " ", prev_md).strip()[:600]
                bits = [f"正文开头：{head}"]
                pcast = _cast_descriptions(_read(root / "canon" / f"chapter_cast_第{number - 1:02d}章.md"))
                if pcast:
                    bits.append("出场：" + "、".join(pcast.keys()))
                prev = "\n".join(bits)
                prev_source = f"chapters/第{number - 1:02d}章.md（chapter_continuity.json 缺，正文兜底）"
    parts.append(_part("上一章状态（衔接）", prev_source, prev, optional=(number == 1)))

    # ③ 出场人物声纹
    # characters.json 是首选真源；0→1 书库可能只有 canon/角色.md 与 chapter_cast，
    # 此时不能报“missing”，要从角色卡/本章作用里取可追溯的人物口径（不编 voice）。
    cast_path = root / "canon" / f"chapter_cast_第{number:02d}章.md"
    cast_desc = _cast_descriptions(_read(cast_path))
    cast_names: set[str] = set(cast_desc)
    chars_json = _read(root / "canon" / "characters.json")
    voices: list[str] = []
    voice_source = "canon/characters.json + canon/chapter_cast_第NN章.md"
    if chars_json:
        try:
            cdata = json.loads(chars_json)
            entries = cdata.get("characters") if isinstance(cdata, dict) else cdata
            for c in entries or []:
                nm = str(c.get("id") or c.get("name") or "").strip()
                if not nm:
                    continue
                # 有在场名单时只取在场的；没有名单时全给（第一章尚无名单的情况）
                if cast_names and nm not in cast_names:
                    continue
                voice = _flat(c.get("voice"))
                ban = _flat(c.get("syntax_ban"))
                if voice and voice != "UNVERIFIED":
                    voices.append(f"{nm}：{voice}" + (f"（禁：{ban}）" if ban else ""))
        except json.JSONDecodeError:
            pass
    if not voices:
        roles_text = _read(root / "canon" / "角色.md")
        roles = _md_sections(roles_text)
        names = list(cast_names) if cast_names else list(roles)
        for nm in names:
            desc = cast_desc.get(nm) or roles.get(nm) or ""
            voice = _voice_from_description(desc)
            if voice:
                voices.append(f"{nm}：{voice}")
        if voices:
            voice_source = "canon/角色.md + canon/chapter_cast_第NN章.md（characters.json 缺失，声纹取角色卡）"
    parts.append(_part("出场人物声纹", voice_source, "\n".join(voices)))

    # ④ 文风指纹（新书可未配置，标 optional，不混进 required missing）
    style = ""
    fp = _read(root / "materials" / "style_fingerprint.json")
    bind = _read(root / "canon" / "style_bind.json")
    if fp or bind:
        style = (fp + "\n" + bind).strip()
    parts.append(_part("文风指纹", "materials/style_fingerprint.json + canon/style_bind.json", style, optional=True))

    # ⑤ 伏笔（本章相关；计划型按卷/章命中，至少带出未回收项）
    #    解析口径走共享出口 load_foreshadow_items：伏笔.md 是人源，json 仅兜底，
    #    章纲卡回填 planted_chapter；不在装配侧另写一套正则（P2-09/10）。
    from server.services.canon_sync import load_foreshadow_items

    fore_items = load_foreshadow_items(root)
    fore_source = "canon/伏笔.md" if (root / "canon" / "伏笔.md").is_file() else "canon/foreshadow.json"
    fore = ""
    if fore_items:
        exact: list[str] = []
        pending: list[str] = []
        for it in fore_items:
            content = re.sub(r"\*\*|__|`", "", str(it.get("content") or "")).strip()
            meta = {
                "status": it.get("status") or "待回收",
                "planted_chapter": it.get("planted_chapter") or 0,
                "planted_volume": it.get("planted_volume") or 0,
                "planned_recover_chapter": it.get("planned_recover_chapter") or 0,
                "planned_recover_volume": it.get("planned_recover_volume") or 0,
            }
            pch = int(meta["planted_chapter"] or 0)
            rch = int(meta["planned_recover_chapter"] or 0)
            status = str(meta["status"])
            line = f"{it.get('id', '')}（{foreshadow_status_text(meta)}）：{content[:90]}"
            if (pch and pch == number) or (rch and rch == number):
                exact.append(line)
            elif status != "已回收":
                pending.append(line)
        # 没有精确命中时，至少把未回收的伏笔带进上下文（第五轮 8 条全空）。
        fore = "\n".join(exact or pending)

    # 2026-12-09：优先用五段式（canon/伏笔.json），比原来的一行式信息量大得多。
    # 五段 = 埋在哪 / 用在哪儿 / 回收在哪 / 回收时读者会怎样 / 写作纪律。
    fore_five = ""
    fj = root / "canon" / "伏笔.json"
    if fj.is_file():
        try:
            fdata = json.loads(_read(fj))
            rows5 = fdata.get("foreshadows") or []
            picked5 = []
            for r in rows5:
                pc = int(r.get("planted_chapter") or 0)
                rc = int(r.get("planned_recover_chapter") or 0)
                if (pc and abs(pc - number) <= 3) or (rc and abs(rc - number) <= 3) \
                        or (not pc and not rc):
                    picked5.append(r)
            if picked5:
                buf = []
                for r in picked5:
                    buf += [
                        f"### {r.get('id')}｜{r.get('name')}",
                        f"- **埋在哪**：{r.get('plant')}",
                        f"- **用在哪儿**：{r.get('use')}",
                        f"- **回收在哪**：{r.get('recover')}",
                        f"- **回收时读者会怎样**：{r.get('reader_feel')}",
                        f"- **写作纪律**：{r.get('discipline')}",
                        "",
                    ]
                fore_five = "\n".join(buf)
                if fdata.get("no_plant"):
                    fore_five += f"\n**不许埋伏的说明**（作者决定）：\n{fdata['no_plant']}\n"
        except Exception:
            fore_five = ""
    if fore_five.strip():
        fore = fore_five
        fore_source = "canon/伏笔.json（五段式）"
    parts.append(_part("本章相关伏笔", fore_source, fore))

    # ⑥ 硬约束（口径表）——新书可未配置，标 optional
    parts.append(_part("口径表（硬约束）", "canon/口径表.md", _read(root / "canon" / "口径表.md"), optional=True))

    # ⑦ 已确认设定（3A 人工勾选入库的 7 类资产；DB 索引即可，不必再扫全 canon）
    #    只带非人物/非伏笔/非大纲：人物走声纹，伏笔走上面的章节相关伏笔，避免重复喂。
    #    这是“候选入库 → 下一章生成真的用上”的闭环；没有就 optional_missing，不报错。
    setting_lines: list[str] = []
    try:
        rows = (
            await session.execute(
                select(Asset)
                .where(
                    Asset.book_id == book_id,
                    Asset.hidden_from_ai.is_(False),
                    Asset.kind.in_(("setting", "place", "item", "org", "event", "concept")),
                )
                .order_by(Asset.updated_at.desc())
                .limit(40)
            )
        ).scalars().all()
        for a in rows:
            summary = _flat(a.summary)[:140]
            setting_lines.append(f"- [{a.kind}] {a.name}：{summary}")
    except Exception as e:  # noqa: BLE001
        _log.warning("装配已确认设定失败：%s", e)
        setting_lines = []
    parts.append(
        _part(
            "已确认设定（人勾选入库）",
            "DB assets / canon/<kind>/*.md",
            "\n".join(setting_lines),
            optional=True,
        )
    )

    # ⑧ 世界观设定（书级真源；0→1 新书七节，旧书可能只有三节，照读）
    #    之前装配根本没有这一块：写手只拿到 274 字卷纲和 4 行口径表，
    #    “世界”从未进入上下文——这是第 1 章不像玄幻的直接原因（2026-12-08）。
    parts.append(
        _part("世界观设定（世界本身）", "outlines/01_大纲与规划/世界观设定.md",
              _read(root / "outlines" / "01_大纲与规划" / "世界观设定.md"), optional=True)
    )

    # ⑨ 总纲（书级）：新书叫 总纲_定稿.md；旧书写的是 总纲_第1卷.md
    outline_src, outline_txt = "", ""
    for rel in ("outlines/01_大纲与规划/总纲_定稿.md", "outlines/01_大纲与规划/总纲_第1卷.md"):
        txt = _read(root / rel)
        if txt.strip():
            outline_src, outline_txt = rel, txt
            break
    parts.append(_part("总纲（书级卖点/冲突引擎/主角弧）", outline_src or "outlines/01_大纲与规划/总纲_定稿.md",
                       outline_txt, optional=True))

    # ⑩ 卷纲 / ⑪ 卷弧（按当前章算卷，缺 chapters_per_volume 按 100 章一卷）
    volume = _current_volume(root, number)
    volume_src = f"outlines/01_大纲与规划/卷纲_第{volume}卷.md"
    volume_txt = _read(root / volume_src)
    if not volume_txt.strip() and volume == 1 and outline_src.endswith("总纲_第1卷.md"):
        volume_txt = ""  # 同一份文件不在两块里重复喂，下面标 optional_missing
    parts.append(_part(f"卷纲（第{volume}卷目标与弧表）", volume_src, volume_txt, optional=True))

    arc_src = f"outlines/01_大纲与规划/卷弧_第{volume}卷.md"
    parts.append(_part(f"卷弧（第{volume}卷逐情节拍）", arc_src, _read(root / arc_src), optional=True))

    # ⑫ 风格范式 + 正面样本（旧作家岗 18 件里的两件，新管线漏了）
    style_parts: list[str] = []
    style_srcs: list[str] = []
    for rel in ("bible/风格范式.md", "materials/正面样本.md"):
        txt = _read(root / rel)
        if txt.strip():
            style_parts.append(txt.strip())
            style_srcs.append(rel)
    style_norm = "\n\n".join(style_parts)
    parts.append(_part("风格范式与正面样本", " + ".join(style_srcs) or "bible/风格范式.md + materials/正面样本.md",
                       style_norm, optional=True))

    # ⑬ 时间线/谁知道什么（clock）：旧作家岗必带，防“人物知道了不该知道的事”
    parts.append(_part("时间线与信息差（clock）", "canon/clock.md",
                       _read(root / "canon" / "clock.md"), optional=True))

    # ⑭ 故事线节点（2026-12-09 新增，对标马良 51 份节点）
    # 只喂「本章附近的节点」：前 2 章 + 本章 + 后 2 章，避免整卷塞进去淹掉章纲。
    story_parts: list[str] = []
    story_dir = root / "canon" / "故事线"
    if story_dir.exists():
        for f in sorted(story_dir.rglob("*.md")):
            if f.name.startswith("_"):
                continue
            txt = _read(f)
            if not txt.strip():
                continue
            m = re.search(r"^planned_chapter:\s*(\d+)", txt, re.M)
            if not m:
                continue
            ch = int(m.group(1))
            if abs(ch - number) <= 2:          # 本章前后各 2 章
                story_parts.append(f"<!-- {f.relative_to(root)} -->\n{txt.strip()}")
    parts.append(_part("故事线节点（本章前后各 2 章；看「选择与代价」「读者看到的那一场」）",
                       "canon/故事线/**", "\n\n".join(story_parts), optional=True))

    # ⑮ 信息悬念地图（2026-12-09 新增）：只喂「读者的钟」+「阶段扣留清单」+ 本章相关的表行
    susp_txt = _read(root / "canon" / "信息悬念地图.md")
    susp_keep = ""
    if susp_txt.strip():
        # 全文喂太长（30 条表），拆：保留「读者的钟」「阶段扣留清单」，表只留本章附近的
        keep_parts: list[str] = []
        for sec in ("三、读者的钟", "四、阶段扣留清单"):
            i = susp_txt.find("## " + sec)
            if i >= 0:
                j = susp_txt.find("\n## ", i + 3)
                keep_parts.append(susp_txt[i:j if j > 0 else len(susp_txt)].strip())
        # 表：只留含「第N章」且 N 在本章附近的
        ti = susp_txt.find("## 一、信息表")
        if ti >= 0:
            tj = susp_txt.find("\n## ", ti + 3)
            table = susp_txt[ti:tj if tj > 0 else len(susp_txt)]
            rows = [ln for ln in table.splitlines() if ln.strip().startswith("|")]
            picked = [rows[0]] if rows else []
            if len(rows) > 1:
                picked.append(rows[1])      # 分隔线
            for r in rows[2:]:
                chs = [int(x) for x in re.findall(r"第\s*(\d+)\s*章", r)]
                if not chs or any(abs(c - number) <= 3 for c in chs):
                    picked.append(r)
            keep_parts.insert(0, "## 一、信息表（只列与本章相关的行）\n" + "\n".join(picked))
        susp_keep = "\n\n".join(keep_parts)
    parts.append(_part("信息悬念地图（读者的钟 / 必须扣留 / 本章相关信息行）",
                       "canon/信息悬念地图.md", susp_keep, optional=True))

    # ⑯ 前文样本量化（2026-12-09 新增，缺口 #12）
    # 第 1 章没有前文 → 空；第 2 章起，从已写章节量出句长/段长/对白占比喂给写手。
    prev_fp_txt, prev_fp = _prev_prose_fingerprint(root, number)
    parts.append(_part("前文样本量化（已写章节实测，贴着这个区间写）",
                       "chapters/第*章.md（实测）", prev_fp_txt, optional=True))

    # ⑰ 数值总账 + 时间线（2026-12-09 新增，缺口 #13）
    # 马良硬规矩：总账「必须对得上」，推不出来的进待确认；时间线要标「正文写明 / 推算」。
    ledger_txt = ""
    lj = root / "canon" / "数值总账.json"
    if lj.is_file():
        try:
            ld = json.loads(_read(lj))
            items = ld.get("items") or []
            pend = ld.get("pending") or []
            if items:
                buf = ["## 数值总账（从已写正文累计，写作时不许与之矛盾）"]
                for it in items[:20]:
                    moves = it.get("moves") or []
                    last = moves[-1] if moves else {}
                    buf.append(
                        f"- **{it.get('item')}（{it.get('unit')}）**：当前结余 {it.get('balance')}，"
                        f"最近一笔记在「第{last.get('chapter')}章：{str(last.get('quote'))[:40]}」")
                if pend:
                    buf.append("")
                    buf.append("**待确认（抽不准，不许当依据）**：")
                    for x in pend[:5]:
                        buf.append(f"- 第{x.get('chapter')}章：{str(x.get('reason'))[:40]}｜{str(x.get('quote'))[:40]}")
                ledger_txt = "\n".join(buf)
        except Exception:
            ledger_txt = ""
    parts.append(_part("数值总账（写钱/物/数时必须对得上）", "canon/数值总账.json",
                       ledger_txt, optional=True))

    # ⑱ 时间线（逐章时间 + 标注是写明还是推算）
    time_txt = ""
    tj = root / "canon" / "时间线.json"
    if tj.is_file():
        try:
            td = json.loads(_read(tj))
            rows = td.get("chapters") or []
            near = [r for r in rows if abs(int(r.get("chapter") or 0) - number) <= 3]
            if near:
                buf = ["## 时间线（本章前后的书中时间）"]
                for r in near:
                    mark = r.get("mark") or "（未写）"
                    cert = r.get("certainty")
                    tag = {"high": "正文写明", "medium": "推算", "low": "未写"}.get(cert, cert)
                    buf.append(f"- 第{r.get('chapter')}章：{mark}　[{tag}]")
                time_txt = "\n".join(buf)
        except Exception:
            time_txt = ""
    parts.append(_part("逐章时间表（本章前后，标注写明还是推算）", "canon/时间线.json",
                       time_txt, optional=True))

    # ⑲ 价目与道具（2026-12-09 新增，缺口 #9）
    # 马良的价目表是独立一篇（粮价/工食/市井/陋规 四层），每项有具体数字。
    parts.append(_part("价目与道具（写钱、写物、写数时必须照此，不许随口变）",
                       "canon/价目与道具.md",
                       _read(root / "canon" / "价目与道具.md"), optional=True))



    total = sum(p["bytes"] for p in parts)
    missing = [p["label"] for p in parts if p["missing"]]
    optional_missing = [p["label"] for p in parts if p.get("optional_missing")]
    over = [p["label"] for p in parts if p["bytes"] > budget]

    return {
        "ok": True,
        "chapter": number,
        "parts": parts,
        "total_bytes": total,
        "budget": budget,
        "within_budget": total <= budget,
        "missing": missing,
        "optional_missing": optional_missing,
        "over_budget_parts": over,
        # 2026-12-09 加：前文写法指纹，供 check_chapter 做文风漂移检测（缺口 #14）
        "prev_prose_fingerprint": prev_fp,
    }


@router.post("/{book_id}/chapters/{number}/draft")
async def create_draft(
    book_id: str,
    number: int,
    body: DraftIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """把装配好的上下文 + 指令存成草稿请求（实际生成由任务系统执行）。

    这里只负责"落装配快照 + 建任务"，不假装已经生成。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rel = f"drafts/ch{number:02d}_{ts}.json"
    path = safe_join(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "chapter": number,
        "instruction": body.instruction,
        "model": body.model,
        "created_at": datetime.now().isoformat(),
        "context": ctx,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    return {
        "ok": True,
        "draft": rel,
        "context_total_bytes": ctx["total_bytes"],
        "within_budget": ctx["within_budget"],
        "missing": ctx["missing"],
        "note": "装配已落盘；实际生成由任务系统执行",
    }


@router.get("/{book_id}/drafts")
async def list_drafts(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    book = await _own_book(book_id, user, session)
    d = Path(book.content_root) / "drafts"
    if not d.is_dir():
        return {"ok": True, "drafts": []}
    items = []
    for p in sorted(d.glob("ch*.json"), reverse=True):
        st = p.stat()
        items.append(
            {
                "rel_path": f"drafts/{p.name}",
                "name": p.name,
                "bytes": st.st_size,
                "created": datetime.fromtimestamp(st.st_mtime).isoformat(),
            }
        )
    return {"ok": True, "drafts": items}


@router.post("/{book_id}/drafts/{name:path}/adopt")
async def adopt_draft(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """采纳草稿：把草稿里的正文写进正式章节（需草稿含 text 字段）。

    审查 P1（#1）：前端曾把 `drafts/ch01.json` 整段塞进 {name}，编码成 %2F 后
    路由匹配不上直接 405。这里用 `:path` 兜住两种写法，并统一取 basename，
    调用方传相对路径或纯文件名都能工作。
    """
    import hashlib

    name = Path(name).name
    if not name or not name.endswith(".json"):
        raise HTTPException(status_code=400, detail="草稿名不合法（应形如 ch01_20261203_120000.json）")
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    dpath = safe_join(root, f"drafts/{name}")
    if not dpath.is_file():
        raise HTTPException(status_code=404, detail=f"草稿不存在：drafts/{name}")


    try:
        data = json.loads(dpath.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"草稿格式错误：{e}") from e

    text = data.get("text") or ""
    number = int(data.get("chapter") or 0)
    if not text or not number:
        raise HTTPException(status_code=400, detail="草稿缺少 text/chapter，无法采纳")

    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()

    rel = ch.rel_path if ch else f"chapters/第{number:02d}章.md"
    target = safe_join(root, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    # 写前备份（命名与 chapters.py 保存同口径：第NN章.<ts>.md.bak）。
    # P2-06：目标 0 字节时不生成 .bak（空备份没有信息量）；非空时 .bak 字节数
    # 必须等于原文件，读完即校验，不允许写出 0 字节备份。
    old_bytes = target.read_bytes() if target.is_file() else b""
    if target.is_file() and target.stat().st_size > 0:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        bak = target.with_name(f"{target.stem}.{ts}{target.suffix}.bak")
        bak.write_bytes(old_bytes)
        if bak.stat().st_size != len(old_bytes):
            raise HTTPException(status_code=500, detail="备份字节数与原文件不一致")
    target.write_text(text, encoding="utf-8", newline="\n")
    if target.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    if ch is None:
        title = data.get("title", "")
        if not title:
            try:
                from server.routers.chapters import _title_from_outline
                title = _title_from_outline(root, number)
            except Exception:
                title = ""
        ch = Chapter(book_id=book_id, number=number, title=title, rel_path=rel,
                     md5="", word_count=len(re.sub(r"\s+", "", text)))
        session.add(ch)
    else:
        ch.word_count = len(re.sub(r"\s+", "", text))
    # 审查 P3（#18）：采纳只改字数、md5 陈旧，要等重启对账才修。这里同步写回。
    ch.md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    await session.commit()

    # 正文落盘后立刻重建档案并同步资产索引：下一章装配要用
    # chapter_continuity / chapter_cast / character_state；不刷新的话，
    # 一键下一章只能退到“上一章开头 600 字”，设定面板也仍是一片 0。
    archive: dict = {}
    assets_sync: dict = {}
    try:
        from server.services.archive_build_service import build_archive
        from server.services.canon_sync import sync_assets

        archive = build_archive(root)
        assets_sync = await sync_assets(session, book)
    except Exception as e:  # noqa: BLE001
        archive = {"ok": False, "error": str(e)[:300]}
        assets_sync = {"ok": False, "error": str(e)[:300]}

    # 正文采纳后再写角色记忆：未采纳的草稿不能污染下一章的角色认知。
    memory: dict = {}
    try:
        ss = data.get("scene_sim") or {}
        events_rel = str(ss.get("events_path") or "")
        if events_rel:
            events_path = safe_join(root, events_rel)
            if events_path.is_file():
                events_doc = json.loads(events_path.read_text(encoding="utf-8"))
                from server.services.scene_sim_service import write_character_memory_from_events

                memory = write_character_memory_from_events(root, number, events_doc)
    except Exception as e:  # noqa: BLE001
        memory = {"ok": False, "error": str(e)[:300]}

    return {"ok": True, "adopted_to": rel, "word_count": ch.word_count, "chapter": number,
            "archive": archive, "assets_sync": assets_sync, "character_memory": memory}

# ============ 逐段 diff（2026-12-09 新增，缺口 #19）============
# 对标马良：AI 改动时显示 diff，可逐段保留或还原。

@router.post("/{book_id}/drafts/diff")
async def diff_two_drafts(
    book_id: str,
    body: dict,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """对比两份草稿（或草稿 vs 当前正文）。

    body: {"old": "ch01_xxx.json" | "chapters/第01章.md", "new": "ch01_yyy.json"}
    两个都可以是 drafts/ 下的草稿名，或 chapters/ 下的正文章节路径。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    def _load_text(spec: str) -> tuple[str, str]:
        spec = str(spec or "").strip().replace("\\", "/")
        if not spec:
            return "", ""
        if spec.startswith("chapters/"):
            f = safe_join(root, spec)
            return (_read(f), spec) if f.is_file() else ("", spec)
        name = spec if spec.startswith("drafts/") else f"drafts/{spec}"
        f = safe_join(root, name)
        if not f.is_file():
            return "", name
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return str(d.get("text") or ""), name
        except Exception:
            return "", name

    old_text, old_src = _load_text(body.get("old") or "")
    new_text, new_src = _load_text(body.get("new") or "")
    if not old_text and not new_text:
        raise HTTPException(status_code=400, detail="两版都读不到内容（检查草稿名或章节路径）")

    from server.services.prose_diff import diff_paragraphs
    result = diff_paragraphs(old_text, new_text)
    return {"ok": True, "old_source": old_src, "new_source": new_src, **result}


@router.post("/{book_id}/drafts/merge")
async def merge_draft_segments(
    book_id: str,
    body: dict,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """按逐段选择结果合成一份新草稿（不覆盖任何已有文件）。

    body: {"old": "...", "new": "...", "keep": {"changed:3": "old", ...}, "save_as": "ch01_merged.json"}
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    def _load_text(spec: str) -> str:
        spec = str(spec or "").strip().replace("\\", "/")
        if spec.startswith("chapters/"):
            f = safe_join(root, spec)
            return _read(f) if f.is_file() else ""
        name = spec if spec.startswith("drafts/") else f"drafts/{spec}"
        f = safe_join(root, name)
        if not f.is_file():
            return ""
        try:
            return str(json.loads(f.read_text(encoding="utf-8")).get("text") or "")
        except Exception:
            return ""

    old_text = _load_text(body.get("old") or "")
    new_text = _load_text(body.get("new") or "")
    from server.services.prose_diff import diff_paragraphs, merge_paragraphs

    diff = diff_paragraphs(old_text, new_text)
    merged = merge_paragraphs(diff["rows"], body.get("keep") or {})

    save_as = str(body.get("save_as") or "").strip()
    if not save_as:
        from datetime import datetime as _dt
        save_as = f"ch_merged_{_dt.now().strftime('%Y%m%d_%H%M%S')}.json"
    if not save_as.startswith("drafts/"):
        save_as = f"drafts/{save_as}"
    target = safe_join(root, save_as)
    payload = {
        "chapter": 0,
        "text": merged,
        "words": len(re.findall(r"[\u4e00-\u9fff]", merged)),
        "instruction": "逐段合并",
        "created_at": __import__("datetime").datetime.now().isoformat(),
        "merged_from": [body.get("old"), body.get("new")],
    }
    _write_verified(target, json.dumps(payload, ensure_ascii=False, indent=2))
    return {"ok": True, "saved_to": save_as, "words": payload["words"],
            "summary": diff["summary"]}


# ============ 真实生成（LLM） ============


class GenerateIn(BaseModel):
    instruction: str = Field(default="", max_length=4000)
    check: bool = True  # 生成后是否跑质检
    # UI 手动点「开始生成」时 true：跳过幂等回放，否则同参数第二次点会回放上一份旧草稿
    force: bool = False
    # 自动修复轮数（0=不修，最多 3）。一键下一章默认 2 轮。
    repair_rounds: int = Field(default=0, ge=0, le=3)
    # 2026-12-09：场景模拟模式（角色 agent 轮流说话/做事 → 叙述者合成）。
    # 默认 false，不改变现有一次性生成；显式开启才走 scene_sim。
    scene_sim: bool = False


async def _set_step(
    session: AsyncSession,
    task_id: str,
    step: str,
    progress: int,
    checkpoint: dict,
    event: str = "",
) -> None:
    """写 task 的 step 级 checkpoint（崩溃可续跑）。"""
    from lib.models import Task, TaskEvent

    t = (await session.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
    if t is None:
        return
    t.step = step
    t.progress = progress
    t.checkpoint = json.dumps(checkpoint, ensure_ascii=False)
    if event:
        session.add(TaskEvent(task_id=task_id, message=event))
    await session.commit()


def _register_worker_runners() -> None:
    """把生成任务注册到后台 worker（豆包审查 B-P0：真消费端）。"""
    from server.services import book_bootstrap_service, task_worker

    def _run_generate(payload: dict, hooks) -> dict:
        """后台线程里执行的生成任务：装配 → 生成 → 落盘草稿 → 质检。"""
        import asyncio

        return asyncio.run(_async_generate(payload, hooks))

    def _run_bootstrap(payload: dict, hooks) -> dict:
        """后台线程里执行的一键开书：开书材料 → 第 1 章 → 质检/采纳。"""
        import asyncio

        return asyncio.run(book_bootstrap_service.run(payload, hooks))

    task_worker.register("generate_chapter", _run_generate)
    task_worker.register("book_bootstrap", _run_bootstrap)


def ensure_generation_worker() -> None:
    """给书库等路由用：确保 worker 和两类 runner 都已注册/启动。"""
    from server.services import task_worker

    _register_runners_once()
    task_worker.start_worker()


async def _async_generate(payload: dict, hooks) -> dict:
    """异步生成实体（在 worker 线程的独立事件循环里跑）。"""
    from lib.db import get_session_factory
    from lib.models import Book, User
    from server.services import idempotency_service as idem
    from server.services import llm_service

    book_id = payload.get("book_id") or ""
    number = int(payload.get("chapter") or 1)
    instruction = payload.get("instruction") or ""
    idem_key = payload.get("idem_key") or ""
    user_id = payload.get("user_id") or ""
    auto_apply = bool(payload.get("auto_apply"))
    expand_short = bool(payload.get("expand_short"))
    auto_card = bool(payload.get("auto_card"))
    try:
        repair_rounds = max(0, min(3, int(payload.get("repair_rounds") or 0)))
    except Exception:
        repair_rounds = 0

    factory = get_session_factory()
    async with factory() as session:
        book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
        if book is None:
            return {"_failed": True, "error": "小说不存在"}
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            return {"_failed": True, "error": "用户不存在"}

        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        # P1-04：清洁机没有凭证时，任务里也先给可操作的提示，不产生“全部档位失败”的红记录
        ready = await llm_service.generation_readiness(user.id, "writer")
        if not ready.get("ready"):
            return {"_failed": True, "code": "NO_MODEL", "error": ready.get("hint")}
        root = Path(book.content_root)

        def _cancel(note: str = "用户取消") -> dict:
            return {"_failed": True, "error": note}

        draft_path = None

        def _cancel_and_cleanup(note: str) -> dict:
            """取消：删掉本次已落的草稿，不留孤儿文件。"""
            nonlocal draft_path
            if draft_path is not None:
                try:
                    draft_path.unlink()
                except Exception:
                    pass
                draft_path = None
            return _cancel(note)

        if hooks.cancelled():
            return _cancel()

        # 1A：一键下一章缺章纲卡时，先在 worker 里补卡并落盘。
        # 不覆盖已有卡；卡的结构校验/读回都在 chapter_card_service 内。
        auto_card_info: dict = {"generated": False}
        if auto_card:
            from server.services.chapter_card_service import ensure_chapter_card

            auto_card_info = await ensure_chapter_card(book, number, instruction, hooks)
            if not auto_card_info.get("ok"):
                if auto_card_info.get("cancelled") or hooks.cancelled():
                    return _cancel("用户取消（自动章纲卡）")
                return {
                    "_failed": True,
                    "error": str(auto_card_info.get("error") or "自动生成章纲卡失败"),
                    "auto_card": auto_card_info,
                }
            if auto_card_info.get("generated"):
                hooks.checkpoint({
                    "chapter": number,
                    "auto_card": auto_card_info,
                })

        hooks.progress("plan", 10, "装配上下文…")
        ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
        hooks.checkpoint({"chapter": number, "context_bytes": ctx["total_bytes"],
                          "context_missing": ctx["missing"]})
        hooks.progress("plan", 25, f"装配完成：{ctx['total_bytes']}B，缺 {len(ctx['missing'])} 项")

        # 空上下文拦截：没指令、也没装配到任何正文/章纲，模型只会回一段「你什么都没给我」，
        # 既烧 token 又产出一份看着像草稿的垃圾。这里直接报可操作的错，不调模型。
        meaningful = sum(len(str(p.get("text") or "").strip()) for p in ctx.get("parts", []))
        if not instruction.strip() and meaningful < 100:
            return {
                "_failed": True,
                "error": "本章没有可写的输入：既没有章纲卡/设定/上文，也没有给指令。"
                         "先在生成框里写一句「这一章要写什么」，或先补章纲卡。",
            }

        if hooks.cancelled():
            return _cancel()

        writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
        qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
        hooks.progress("draft", 40, "生成中…")
        # 取消检查透传到 api_client：用户取消后不再继续尝试下一档，少烧 token
        # 2026-12-09 加：生成前后给 canon/outlines 拍快照（缺口 #3 写入权限隔离）
        _canon_before = _snapshot_canon(root)
        # 2026-12-09：两种生成路由，共用后面的草稿/质检/机检/采纳链路。
        # - one_shot：现有 chapter_draft 一次性写全章
        # - scene_sim：先让角色 agent 在 SceneState 里出回合，再由叙述者合成
        if payload.get("scene_sim"):
            from server.services import scene_sim_service

            hooks.progress("draft", 40, "场景模拟：拆场 → 角色回合 → 叙述者合成…")
            gen = scene_sim_service.run_scene_sim(
                ctx, root, number,
                instruction=instruction,
                model=writer_model,
                hooks=hooks,
            )
        else:
            gen = llm_service.generate_chapter(ctx, instruction, model=writer_model,
                                               cancel_check=hooks.cancelled)
        _canon_changed = _diff_canon(_canon_before, _snapshot_canon(root))
        if _canon_changed:
            ckpt["canon_guard_hits"] = _canon_changed
            hooks.progress("draft", 42,
                           f"⚠ 生成期间 canon 被改动 {len(_canon_changed)} 处（已记录，未回滚）")
        if not gen.get("ok"):
            if gen.get("cancelled") or hooks.cancelled():
                return _cancel("用户取消（生成已中止）")
            return {"_failed": True, "error": str(gen.get("error") or "生成失败")}

        # 取消发生在生成期间：模型已跑完但结果不要了，不落草稿
        if hooks.cancelled():
            return _cancel("用户取消（未落草稿）")

        text = gen["text"]
        words = llm_service.word_count(text)
        hooks.progress("draft", 70, f"生成完成：{words} 字")

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        rel = f"drafts/ch{number:02d}_{ts}.json"
        dpayload = {
            "chapter": number, "text": text, "instruction": instruction,
            "model": gen.get("model"), "tier": gen.get("tier"),
            "degraded": gen.get("degraded"),
            "created_at": datetime.now().isoformat(),
            "task_id": hooks.task_id,
            "context_bytes": ctx["total_bytes"], "context_missing": ctx["missing"],
            "scene_sim": gen.get("scene_sim"),
        }
        draft_path = llm_service.save_draft_file(root, rel, dpayload)

        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（草稿已撤）")

        # 一键开书：首稿低于 2200 字时只扩写一轮；扩写稿必须重新走
        # LLM 质检 + 机检，质量不合格就不自动采纳，不用短稿凑“完成”。
        expand_history: list[dict] = []
        expand_target = 2200
        if expand_short and words < expand_target:
            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（扩写前）")
            hooks.progress("draft", 76, f"字数不足：{words}，扩写中…")
            before_words = words
            exp = llm_service.expand_chapter(
                ctx, text, target_words=expand_target, model=writer_model,
                cancel_check=hooks.cancelled,
            )
            if exp.get("cancelled") or hooks.cancelled():
                return _cancel_and_cleanup("用户取消（扩写中止）")
            if exp.get("ok"):
                exp_text = str(exp.get("text") or "").strip()
                exp_words = llm_service.word_count(exp_text)
                if exp_text and exp_words > before_words:
                    text = exp_text
                    words = exp_words
                    expand_history.append({
                        "ok": True, "before_words": before_words,
                        "after_words": exp_words, "model": exp.get("model"),
                    })
                else:
                    expand_history.append({"ok": False, "error": "扩写没有增加字数"})
            else:
                expand_history.append({"ok": False, "error": exp.get("error") or "扩写失败"})
            dpayload.update({"text": text, "words": words,
                             "expand_history": expand_history})
            draft_path = llm_service.save_draft_file(root, rel, dpayload)

        hooks.progress("check", 85, "质检中…")
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（质检未开始）")
        check = llm_service.check_chapter(ctx, text, model=qc_model,
                                          cancel_check=hooks.cancelled)
        if check.get("cancelled") or hooks.cancelled():
            return _cancel_and_cleanup("用户取消（质检中止）")
        dpayload["check"] = check
        dpayload["repair_history"] = []
        dpayload["expand_history"] = expand_history
        draft_path = llm_service.save_draft_file(root, rel, dpayload)

        # 自动修复：只修 LLM 质检的 P1；最多 repair_rounds 轮，每轮重新质检。
        # 修不动就保留上一稿并标 needs_attention，不静默当通过（T2）。
        repair_history: list[dict] = []
        for rnd in range(1, repair_rounds + 1):
            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（自动修稿前）")
            if not check.get("ok") or check.get("pass"):
                break
            p1_items = [
                i for i in (check.get("issues") or [])
                if isinstance(i, dict) and str(i.get("level", "")).upper() == "P1"
            ]
            if not p1_items:
                break
            hooks.progress("check", 85 + min(3, rnd), f"自动修稿第 {rnd} 轮…")
            before_words = words
            rep = llm_service.repair_chapter(
                ctx, text, p1_items, model=writer_model, cancel_check=hooks.cancelled
            )
            if rep.get("cancelled") or hooks.cancelled():
                return _cancel_and_cleanup("用户取消（自动修稿中止）")
            if not rep.get("ok"):
                repair_history.append({"round": rnd, "ok": False, "error": rep.get("error")})
                break
            text = rep["text"]
            words = llm_service.word_count(text)
            check = llm_service.check_chapter(ctx, text, model=qc_model,
                                              cancel_check=hooks.cancelled)
            if check.get("cancelled") or hooks.cancelled():
                return _cancel_and_cleanup("用户取消（修复后质检中止）")
            repair_history.append({
                "round": rnd,
                "ok": True,
                "before_words": before_words,
                "after_words": words,
                "p1": check.get("p1_count"),
                "pass": check.get("pass"),
            })
            dpayload.update({
                "text": text, "words": words, "check": check,
                "repair_history": repair_history,
            })
            draft_path = llm_service.save_draft_file(root, rel, dpayload)

        # 机检闸门（含番茄必查；对最终稿跑）
        gates: dict = {}
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（机检未开始）")
        try:
            from server.services import gate_service

            task_card = next((p["text"] for p in ctx.get("parts", [])
                              if p["label"].startswith("章纲卡")), "")
            baseline = next((p["text"] for p in ctx.get("parts", [])
                             if p["label"].startswith("文风")), "")
            gates = gate_service.run_all(text=text, task=task_card, book_dir=root,
                                         book_slug=book.slug, baseline=baseline,
                                         chapter=number)
            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（机检后）")
            dpayload["gates"] = gates
            draft_path = llm_service.save_draft_file(root, rel, dpayload)
        except Exception as e:  # noqa: BLE001
            gates = {"error": str(e)[:200]}

        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（提交前）")

        # 一键下一章：LLM 质检或机检仍有 P1（或质检失败）时不自动写正文，
        # 草稿保留待人工复核；只有“两条轨道都无 P1”才自动写入。
        # 写入前再查一次目标章，防并发覆盖。
        machine_p1, machine_p2 = gate_service.count_gate_levels(gates)
        machine_p0 = gate_service.count_gate_p0(gates)
        # 机检本身失败/不可用也必须阻断自动写入：不能把“没跑起来”当成“没问题”。
        machine_failed = not bool(gates.get("ok"))
        p1_remaining = 0 if (check.get("ok") and check.get("pass")) else int(check.get("p1_count") or 0)
        length_short = bool(expand_short and words < expand_target)
        needs_attention = ((not check.get("ok")) or bool(p1_remaining)
                           or bool(machine_p0) or bool(machine_p1)
                           or machine_failed or length_short)
        auto_adopted = False
        adopted_to = ""
        auto_apply_blocked = bool(auto_apply and needs_attention)
        if auto_apply and not auto_apply_blocked:
            old = (
                await session.execute(
                    select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number)
                )
            ).scalar_one_or_none()
            if old is not None:
                old_path = safe_join(root, old.rel_path)
                if old_path.is_file() and old_path.stat().st_size > 0:
                    return {"_failed": True, "error": f"第 {number} 章已有正文，未自动写入（草稿保留：{rel}）"}
            try:
                ar = await adopt_draft(book_id, rel, user, session)
                auto_adopted = bool(ar.get("ok"))
                adopted_to = str(ar.get("adopted_to") or "")
            except HTTPException as e:
                return {"_failed": True, "error": f"自动写入失败：{e.detail}（草稿保留：{rel}）"}

        hooks.progress("commit", 98, "完成")
        result = {
            "chapter": number, "draft": rel, "words": words,
            "model": gen.get("model"), "tier": gen.get("tier"),
            "check_pass": check.get("pass"),
            # 结果面板要展示的东西：不返回正文/问题，用户只能看到一个文件名
            "preview": text[:800],
            "p1": check.get("p1_count"),
            "p2": check.get("p2_count"),
            "summary": check.get("summary") or "",
            "issues": [
                {"level": i.get("level"), "why": i.get("why") or i.get("detail") or ""}
                for i in (check.get("issues") or [])[:20]
            ],
            "gates_available": gates.get("all_available"),
            # 与草稿 JSON 同一份 gates：前端不再显示一个“另一套”计数
            "gates": gates,
            "scene_sim": gen.get("scene_sim"),
            "machine_p1": machine_p1,
            "machine_p2": machine_p2,
            "repair_rounds": repair_rounds,
            "repair_history": repair_history,
            "expand_history": expand_history,
            "auto_card": auto_card_info,
            "needs_attention": needs_attention,
            "auto_adopted": auto_adopted,
            "adopted_to": adopted_to,
            "auto_apply_blocked": auto_apply_blocked,
            "auto_apply_note": (
                "质检仍有 P1，草稿已保留，未自动写入正文；请人工复核后再采纳"
                if auto_apply_blocked and ((not check.get("ok")) or p1_remaining)
                else ("扩写后字数仍低于 2200，草稿已保留，未自动写入正文；请人工复核后再采纳"
                      if auto_apply_blocked and length_short
                      else ("机检有不可用项/执行失败，草稿已保留，未自动写入正文；请人工复核后再采纳"
                            if auto_apply_blocked and machine_failed
                            else ("机检仍有 P1，草稿已保留，未自动写入正文；请人工复核后再采纳"
                                  if auto_apply_blocked else "")))
            ),
        }
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（记结果前）")
        if idem_key:
            idem.remember(idem_key, "succeeded", hooks.task_id, result=result)
        return result


def _register_runners_once() -> None:
    from server.services import task_worker

    need = {"generate_chapter", "book_bootstrap"}
    if need - set(task_worker.status()["registered_kinds"]):
        _register_worker_runners()


async def _ensure_model_ready(user: User, role: str = "writer") -> None:
    """P1-04：生成前检查是否真有可用模型通道；没有就给人话，而不是“全部档位失败”。"""
    from server.services import llm_service

    ready = await llm_service.generation_readiness(user.id, role)
    if not ready.get("ready"):
        raise HTTPException(status_code=400, detail=ready.get("hint") or "还没有可用的模型通道，请先在设置里配置模型")


@router.post("/{book_id}/chapters/{number}/generate-async")
async def generate_chapter_async(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """**异步生成**：入队后立即返回 task_id，后台 worker 真正执行（豆包审查 B-P0）。

    与同步 `/generate` 的区别：
    - 立即返回，HTTP 不再被 LLM 调用阻塞（原来 nginx 600s 超时会切断请求）
    - 进度/断点写进 DB，前端轮询 `GET /api/tasks/{id}` 看 step/progress
    - 可取消：`POST /api/tasks/{id}/cancel`
    - 失败/超时自动释放幂等键，可重试
    """
    from server.services import task_worker

    _register_runners_once()  # 懒注册（幂等）：确保 runner 在，不依赖 lifespan
    task_worker.start_worker()  # 懒启动（幂等）：保证有消费端
    book = await _own_book(book_id, user, session)

    # 额度闸门：在入队前拦，避免任务列表里多一条"额度不足"的红记录
    from server.services import quota_service

    await quota_service.assert_quota(session, user)

    # 审查 P3（#17）：空指令 + 装配内容不足时，原来会先建一条任务再在 worker 里失败，
    # 任务列表里平白多一条红记录。这里在入队前拦掉，直接给可操作提示。
    if not (body.instruction or "").strip():
        pre = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
        # 风格范式是全书常驻材料，不能拿它冒充“本章有输入”；
        # 只有风格、没有章纲/设定/上文时仍按空输入拦下。
        usable = sum(
            len(str(p.get("text") or ""))
            for p in (pre.get("parts") or [])
            if not str(p.get("label") or "").startswith("风格范式与正面样本")
        )
        if usable < 100:
            raise HTTPException(
                status_code=400,
                detail="本章没有可写的输入：既没有章纲卡/设定/上文，也没有给指令。"
                       "先在生成框里写一句（写什么、什么风格、结尾留什么钩子），或先补章纲卡。",
            )
    # 先校验用户输入，再校验模型通道；空输入不该被“没选模型”盖住。
    await _ensure_model_ready(user, "writer")

    # 幂等：同样请求已成功过 → 直接回放
    from server.services import idempotency_service as idem

    ctx_for_key = {"parts": [{"label": "instr", "text": body.instruction or ""}]}
    idem_key = idem.compute_key(book_id, number, body.instruction or "", "", ctx_for_key)
    if body.force:
        # 用户明确要重新生成：加时间戳绕开旧缓存，避免「再点一次还是上一份稿」
        idem_key = f"{idem_key}:force:{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    hit = idem.replay(idem_key)
    if hit is not None and hit.get("status") == "succeeded":
        hit["ok"] = True
        hit["note"] = "命中幂等缓存，回放首次结果"
        return hit

    r = await task_worker.submit_async(
        "generate_chapter",
        book_id,
        {"user_id": user.id, "chapter": number, "book_id": book_id,
         "instruction": body.instruction or "", "idem_key": idem_key,
         "repair_rounds": body.repair_rounds,
         "scene_sim": bool(body.scene_sim)},
        timeout_s=900,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=429, detail=r.get("error") or "任务提交失败")
    return {"ok": True, "task_id": r["task_id"],
            "poll": f"/api/tasks/{r['task_id']}",
            "note": "已入队，后台执行。轮询 poll 地址看进度；可 POST /api/tasks/{id}/cancel 取消"}


@router.post("/{book_id}/chapters/{number}/scene-sim")
async def generate_scene_sim_async(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """场景模拟生成入口：与 /generate-async 共用草稿/质检/机检/采纳链路。

    显式独立路由，避免默认一次性生成被悄悄换掉；前端/脚本可单独调用。
    """
    body = GenerateIn(
        instruction=body.instruction,
        check=body.check,
        force=body.force,
        repair_rounds=body.repair_rounds,
        scene_sim=True,
    )
    return await generate_chapter_async(book_id, number, body, user, session)


@router.post("/{book_id}/next-chapter/generate-async")
async def generate_next_chapter_async(
    book_id: str,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """一键下一章：定位下一章 → 缺卡先自动补章纲卡 → 生成 → 自动修复 → 质检/机检 → 自动写入正文。

    安全边界：
    - 只写“下一章”；下一章已有正文时直接 409，绝不覆盖。
    - 没有章纲卡时自动生成并落盘（1A）；已有卡以人的文件为准，不覆盖。
    - 首稿低于 2200 字自动扩写一次（2A），扩写后仍要重新质检/机检。
    - 自动写入走 adopt_draft 同一套备份/读回逻辑；写入前会再检查一次。
    """
    from server.services import task_worker

    _register_runners_once()
    task_worker.start_worker()
    book = await _own_book(book_id, user, session)

    from server.services import quota_service

    await quota_service.assert_quota(session, user)
    await _ensure_model_ready(user, "writer")

    last = (
        await session.execute(
            select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number.desc())
        )
    ).scalars().first()
    number = (last.number + 1) if last is not None else 1

    existing = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if existing is not None:
        p = safe_join(Path(book.content_root), existing.rel_path)
        if p.is_file() and p.stat().st_size > 0:
            raise HTTPException(
                status_code=409,
                detail=f"第 {number} 章已经有正文，不能一键覆盖。请先清空/删除这一章，或直接在当前章使用「整章生成」。",
            )

    # 缺章纲卡不再 400：入队后先自动生成卡并落盘（1A）。已有卡一律以人的文件为准。
    root = Path(book.content_root)
    from server.services.chapter_card_service import has_chapter_card

    auto_card = not has_chapter_card(root, number)

    from server.services import idempotency_service as idem

    idem_key = idem.compute_key(book_id, number, body.instruction or "", "", {"next": True})
    if body.force:
        idem_key = f"{idem_key}:force:{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    hit = idem.replay(idem_key)
    if hit is not None and hit.get("status") == "succeeded" and hit.get("result", {}).get("auto_adopted"):
        hit["ok"] = True
        hit["chapter"] = int(hit.get("result", {}).get("chapter") or number)
        hit["note"] = "命中幂等缓存，回放首次一键下一章结果"
        return hit
    if hit is not None and hit.get("status") == "already_running":
        hit["ok"] = True
        hit["chapter"] = number
        return hit

    r = await task_worker.submit_async(
        "generate_chapter",
        book_id,
        {
            "user_id": user.id,
            "chapter": number,
            "book_id": book_id,
            "instruction": body.instruction or "",
            "idem_key": idem_key,
            "auto_apply": True,
            "auto_card": auto_card,
            "expand_short": True,
            "repair_rounds": body.repair_rounds if body.repair_rounds else 2,
            "scene_sim": bool(body.scene_sim),
        },
        timeout_s=1200,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=429, detail=r.get("error") or "任务提交失败")
    return {
        "ok": True,
        "task_id": r["task_id"],
        "chapter": number,
        "auto_card": auto_card,
        "expand_short": True,
        "poll": f"/api/tasks/{r['task_id']}",
        "note": (
            f"已入队：第 {number} 章缺章纲卡，先用写作模型自动生成并落盘，再写正文；"
            "生成后自动修复/扩写/质检并写入正文。可在任务列表取消。"
            if auto_card
            else f"已入队：写第 {number} 章，生成后自动修复/扩写/质检并写入正文；可在任务列表取消。"
        ),
    }


@router.post("/{book_id}/chapters/{number}/generate")
async def generate_chapter_route(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """真跑一次生成：装配 → 调模型 → 落盘草稿 → 质检。

    全过程登记进 tasks（step 级 checkpoint），失败也留下轨迹。
    """
    from server.services import llm_service as _ls

    # 额度闸门：超额直接 402，不装配、不进任务队列、不烧上游
    from server.services import quota_service

    await quota_service.assert_quota(session, user)

    _ls.set_user_context(user.id)  # 让 _chat 读到该用户为各 role 配的温度
    _ls.set_book_context(book_id)
    await _ensure_model_ready(user, "writer")
    from lib.models import Task, TaskEvent
    from server.services import llm_service, idempotency_service as idem

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    # 0) 按用户为 writer/qc 配置的模型覆盖默认降级链
    writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
    qc_model = await llm_service.resolve_model_for_role(user.id, "qc")

    # 0b) 装配（幂等 key 依赖上下文全文，须先算出来）
    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    idem_key = idem.compute_key(book_id, number, body.instruction, writer_model, ctx)

    # 0c) 幂等闸门：同样请求重复提交 → 回放首次结果，不重复烧 LLM（T1 代码级）
    #     per-key 锁包住"检查→执行→记账"，杜绝并发双提交。
    with idem.key_lock(idem_key):
        hit = idem.replay(idem_key)
        if hit is not None:
            hit["ok"] = hit.get("status") == "succeeded"
            if hit["ok"]:
                hit["note"] = "命中幂等缓存，回放首次生成结果（未重复调用模型）"
            return hit

        # 1) 建任务
        task = Task(kind="generate_chapter", book_id=book_id, payload=json.dumps(
            {"chapter": number, "idem_key": idem_key}, ensure_ascii=False),
            status="running", step="plan", progress=5)
        session.add(task)
        await session.flush()
        session.add(TaskEvent(task_id=task.id, message=f"开始生成第 {number} 章"))
        await session.commit()
        await session.refresh(task)
        tid = task.id

        # 标记 running（执行中同样请求再进来 → already_running，不重复建任务）
        idem.remember(idem_key, "running", tid)
        ckpt: dict = {"chapter": number, "task": tid, "idem_key": idem_key}

        try:
            ckpt["context_bytes"] = ctx["total_bytes"]
            ckpt["context_missing"] = ctx["missing"]
            await _set_step(session, tid, "plan", 20, ckpt, f"装配完成：{ctx['total_bytes']}B，缺 {len(ctx['missing'])} 项")

            # 3) 调模型（用 writer 配置）
            gen = llm_service.generate_chapter(ctx, body.instruction, model=writer_model)
            if not gen.get("ok"):
                await _set_step(session, tid, "draft", 40, ckpt, f"生成失败：{gen.get('error')}")
                t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one()
                t.status = "failed"
                t.error = str(gen.get("error"))[:800]
                await session.commit()
                idem.remember(idem_key, "failed", tid, error=gen.get("error") or "生成失败")
                return {"ok": False, "task_id": tid, "error": gen.get("error")}

            text = gen["text"]
            ckpt.update({
                "model": gen.get("model"),
                "tier": gen.get("tier"),
                "degraded": gen.get("degraded"),
                "words": llm_service.word_count(text),
                "completion_tokens": gen.get("completion_tokens"),
            })
            await _set_step(session, tid, "draft", 65, ckpt,
                            f"生成完成：{ckpt['words']} 字（{gen.get('model')}）")

            # 4) 落盘草稿
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            rel = f"drafts/ch{number:02d}_{ts}.json"
            payload = {
                "chapter": number,
                "text": text,
                "instruction": body.instruction,
                "model": gen.get("model"),
                "tier": gen.get("tier"),
                "degraded": gen.get("degraded"),
                "created_at": datetime.now().isoformat(),
                "task_id": tid,
                "context_bytes": ctx["total_bytes"],
                "context_missing": ctx["missing"],
            }
            llm_service.save_draft_file(root, rel, payload)
            ckpt["draft"] = rel
            await _set_step(session, tid, "draft", 75, ckpt, f"草稿已落盘：{rel}")

            # 5) 质检
            check: dict = {}
            if body.check:
                check = llm_service.check_chapter(ctx, text, model=qc_model)
                ckpt["check"] = {
                    "ok": check.get("ok"), "pass": check.get("pass"),
                    "p1": check.get("p1_count"), "p2": check.get("p2_count"),
                    "beats": check.get("scene_beats_covered"),
                }
                payload["check"] = check
                llm_service.save_draft_file(root, rel, payload)
                await _set_step(session, tid, "check", 90, ckpt,
                                f"质检：{'通过' if check.get('pass') else '未通过'}"
                                f"（P1 {check.get('p1_count', '?')} / P2 {check.get('p2_count', '?')}）")
            else:
                await _set_step(session, tid, "check", 90, ckpt, "跳过质检")

            # 5b) 机检闸门（engine 现成判据）
            gates: dict = {}
            try:
                from server.services import gate_service
                task_card = next((p["text"] for p in ctx.get("parts", []) if p["label"].startswith("章纲卡")), "")
                baseline = next((p["text"] for p in ctx.get("parts", []) if p["label"].startswith("文风")), "")
                gates = gate_service.run_all(text=text, task=task_card, book_dir=root,
                                             book_slug=book.slug, baseline=baseline,
                                             chapter=number)
                payload["gates"] = gates
                llm_service.save_draft_file(root, rel, payload)
                gate_items = gate_service.collect_issues(gates)
                p1g = sum(1 for i in gate_items if i["level"] == "P1")
                p0g = sum(1 for i in gate_items if i["level"] == "P0")
                ckpt["gates"] = {
                    "available": gates.get("all_available"), "p1": p1g, "p0": p0g,
                    "items": len(gate_items), "problems": gates.get("problems", []),
                }
                await _set_step(session, tid, "check", 95, ckpt,
                                f"机检：8 项共 {len(gate_items)} 条（P0 {p0g} / P1 {p1g}）"
                                + (f"，异常：{';'.join(gates.get('problems', []))}" if gates.get("problems") else ""))
            except Exception as e:
                ckpt["gates"] = {"error": str(e)[:200]}
                await _set_step(session, tid, "check", 95, ckpt, f"机检异常：{str(e)[:80]}")

            # 6) 完成（不自动采纳进正文，采纳是人的决定）
            t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one()
            t.status = "succeeded"
            t.step = "commit"
            t.progress = 100
            t.result = rel
            t.checkpoint = json.dumps(ckpt, ensure_ascii=False)
            session.add(TaskEvent(task_id=tid, message="生成完成，草稿待采纳"))
            await session.commit()

            result_payload = {
                "ok": True,
                "task_id": tid,
                "draft": rel,
                "words": ckpt["words"],
                "model": gen.get("model"),
                "degraded": gen.get("degraded"),
                "check": {
                    "pass": check.get("pass"), "p1_count": check.get("p1_count"),
                    "p2_count": check.get("p2_count"), "summary": check.get("summary"),
                    "issues": check.get("issues", [])[:10],
                } if check else None,
                "gates": gates,
                "note": "草稿已落盘，需人工确认后采纳进正文",
            }
            # 记账：供重复提交回放
            idem.remember(idem_key, "succeeded", tid, result=result_payload)
            return result_payload

        except Exception as e:  # 任何异常都落到任务里，不留黑盒
            t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one_or_none()
            if t is not None:
                t.status = "failed"
                t.error = str(e)[:800]
                session.add(TaskEvent(task_id=tid, message=f"异常：{e}"))
                await session.commit()
            idem.remember(idem_key, "failed", tid, error=str(e))
            return {"ok": False, "task_id": tid, "error": str(e)[:400]}


@router.get("/{book_id}/drafts/{name}")
async def read_draft(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读一个草稿的全文（含质检结果）。"""
    book = await _own_book(book_id, user, session)
    p = safe_join(Path(book.content_root), f"drafts/{name}")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="草稿不存在")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"草稿格式错误：{e}") from e
    return {"ok": True, "draft": data}


# ============ 光标级定向续写（多候选，人工确认） ============


class ContinueIn(BaseModel):
    intent: str = Field(default="continue", max_length=80)
    cursor: int = Field(default=0, ge=0)  # 光标在正文中的字符偏移（前端 textarea.selectionStart）
    before: str = Field(default="", max_length=20000)  # 光标前文本（含）
    after: str = Field(default="", max_length=20000)  # 光标后文本
    count: int = Field(default=3, ge=2, le=3)
    instruction: str = Field(default="", max_length=2000)


@router.post("/{book_id}/chapters/{number}/continue")
async def continue_at_cursor_route(
    book_id: str,
    number: int,
    body: ContinueIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """光标级定向续写：装配本章上下文 + 光标前后段 → 2-3 候选。

    不写任何文件、不改正文（T1：候选必须人工确认插入、人工保存）。
    """
    from server.services import llm_service

    await _own_book(book_id, user, session)  # 鉴权：确认是本人的书
    from server.services import quota_service

    await quota_service.assert_quota(session, user)  # 额度：超额不烧上游
    await _ensure_model_ready(user, "writer")

    # 校验 before/after 与 cursor 自洽（防前端乱传导致上下文错位）
    before = body.before
    after = body.after
    if len(before) != body.cursor:
        # 传了 cursor 但长度不符，以 cursor 为准从 before 截/补（保守：只截不补）
        before = before[: body.cursor]

    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
    result = llm_service.continue_at_cursor(
        ctx,
        intent=body.intent,
        before=before,
        after=after,
        count=body.count,
        instruction=body.instruction,
        model=writer_model,
    )
    result["chapter"] = number
    result["cursor"] = len(before)
    return result


# ---------------- 通用 AI 文本处理（去AI味 / 生成标题 / 自定义指令 / 选中段改写） ----------------

REWRITE_MAX_SELECTED = 2000      # 选中段上限（字）
REWRITE_MAX_INSTRUCTION = 200    # 改写要求上限（字）
REWRITE_MAX_OUTPUT_FLOOR = 4000  # 改写输出长度下限阈值（防整章返回）


class TextTaskIn(BaseModel):
    kind: str = Field(default="custom", max_length=32)  # deai | title | custom | rewrite_selection
    text: str = Field(default="", max_length=60000)
    instruction: str = Field(default="", max_length=2000)
    # 选中段改写专用：选区前后文（只供模型理解，不许改写）
    before: str = Field(default="", max_length=2000)
    after: str = Field(default="", max_length=2000)


_TEXT_TASKS = {
    "deai": (
        "你是小说编辑。对下面这段正文做「去 AI 味」处理：\n"
        "- 只做减法，不改剧情、不加新情节、不改人物设定\n"
        "- 删掉模板化套话（如「仿佛」「似乎」「不禁」「缓缓」「空气仿佛凝固」这类高频词）\n"
        "- 删掉空泛总结句、抒情拔高句\n"
        "- 保留原文信息量与叙事节奏\n"
        "直接输出改后的正文，不要解释、不要加前后缀。\n\n正文：\n{text}"
    ),
    "title": (
        "你是小说编辑。为下面这段正文起一个章节标题：\n"
        "- 6–12 个汉字，有画面感，不剧透关键转折\n"
        "- 不要「第X章」前缀，不要书名号\n"
        "- 只输出标题本身，不要任何解释\n\n正文：\n{text}"
    ),
    "custom": "{instruction}\n\n正文：\n{text}",
}


def _prompt_meta(asset) -> dict:
    """prompt 身份（契约要能核对到具体版本/指纹）。"""
    return {"id": asset.id, "version": asset.version, "fingerprint": asset.fingerprint}


@router.post("/{book_id}/ai/text-task")
async def ai_text_task(
    book_id: str,
    body: TextTaskIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """通用 AI 文本处理：去AI味 / 生成标题 / 自定义指令 / 选中段局部改写。

    **不写文件**（T1：结果返回给前端，人确认后自己保存）。
    局部改写复用本路由（kind=rewrite_selection），不另造 /rewrite 平行接口。
    """
    from server.services import llm_service, quota_service

    await _own_book(book_id, user, session)

    selected = body.text.strip()
    if body.kind == "rewrite_selection":
        # 边界口径对齐任务卡 DB-02 §3.2：一律 400 + 人话
        if not selected:
            raise HTTPException(status_code=400, detail="选中段为空，无法改写")
        if len(selected) > REWRITE_MAX_SELECTED:
            raise HTTPException(
                status_code=400,
                detail=f"选中段过长（{len(selected)} 字，上限 {REWRITE_MAX_SELECTED} 字），请分段改写",
            )
        if len(body.instruction or "") > REWRITE_MAX_INSTRUCTION:
            raise HTTPException(
                status_code=400,
                detail=f"改写要求过长（{len(body.instruction)} 字，上限 {REWRITE_MAX_INSTRUCTION} 字），请精简后再试",
            )
    elif not selected:
        raise HTTPException(status_code=400, detail="正文为空")

    await quota_service.assert_quota(session, user)

    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    # 复用已有角色（不做改写专用角色，避免改动角色体系）
    role = "writer"
    model = await llm_service.resolve_model_for_role(user.id, role)
    temp = await llm_service.resolve_temperature_for_role(user.id, role)

    if body.kind == "rewrite_selection":
        asset = get_prompt("rewrite.selection")
        prompt = asset.render(
            selected=selected,
            before=(body.before or "").strip() or "（无）",
            after=(body.after or "").strip() or "（无）",
            instruction=(body.instruction or "").strip() or "按你的判断改写这一段，保持原意与口吻",
        )
        t0 = time.perf_counter()
        r = llm_service._chat(role, [{"role": "user", "content": prompt}],
                              max_tokens=4000, model=model, allow_web=False,
                              temperature=temp)
        if not r.get("ok"):
            raise HTTPException(status_code=502, detail=f"改写失败：{r.get('error') or '模型无返回'}")
        out = llm_service.strip_code_fence(r.get("text") or "")
        if not out:
            raise HTTPException(status_code=502, detail="改写失败：模型返回为空，请重试")
        # 不允许整章返回：输出规模明显超出选中段时判异常，不静默把整章回给前端
        if len(out) > max(REWRITE_MAX_OUTPUT_FLOOR, len(selected) * 3 + 200):
            raise HTTPException(
                status_code=502,
                detail="模型返回内容异常（疑似整章输出），请缩小选区后重试",
            )
        return {
            "ok": True, "kind": body.kind, "text": out,
            "model": r.get("model"), "tier": r.get("tier_used"),
            "latency": round(time.perf_counter() - t0, 1),
            "prompt": _prompt_meta(asset),
            "note": "未写正文；是否采纳由人确认",
        }

    tpl = _TEXT_TASKS.get(body.kind)
    if tpl is None:
        raise HTTPException(status_code=400, detail=f"不支持的任务类型：{body.kind}")
    prompt = tpl.format(text=body.text[:40000], instruction=body.instruction or "按你的判断处理这段正文")

    if body.kind == "deai" and temp is None:
        temp = 0.3  # 去AI味要低温，减少模型自己发挥
    r = llm_service._chat(role, [{"role": "user", "content": prompt}],
                          max_tokens=8000, model=model, allow_web=False,
                          temperature=temp)
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=r.get("error") or "AI 处理失败")
    out = (r.get("text") or "").strip()
    return {"ok": True, "kind": body.kind, "text": out,
            "model": r.get("model"), "tier": r.get("tier_used")}


# ---------------- AI 审稿（章节级 structured review，只读不改稿） ----------------

REVIEW_MAX_CHARS = 60000  # 超过直接 400，不静默截断（写进 DB-02 接口契约）
REVIEW_MAX_ITEMS = 8

_REVIEW_WRAPPERS = "「」『』“”‘’\"'《》<>【】[]`"
_QUOTED_IN_BASIS = re.compile(r"(?:「|『|\"|“|‘)([^」』\"”’]{6,80})(?:」|』|\"|”|’)")
_MD_SEP_CELL = re.compile(r":?-{2,}:?")


class ReviewIn(BaseModel):
    text: str = Field(default="", max_length=200000)
    max_items: int = Field(default=REVIEW_MAX_ITEMS, ge=1, le=REVIEW_MAX_ITEMS)


def _strip_quote_wrappers(q: str) -> str:
    """模型常给原句套多层引号/书名号，反复剥壳。"""
    q = (q or "").strip()
    for _ in range(3):
        q2 = q.strip(_REVIEW_WRAPPERS).strip()
        if q2 == q:
            break
        q = q2
    return q


def _norm_review_cat(raw: str) -> tuple[int, str]:
    """分类归一：0=明确冲突、1=需作者确认、2=表达建议。"""
    s = (raw or "").strip()
    if "明确" in s or "冲突" in s:
        return 0, "明确冲突"
    if "确认" in s or "疑点" in s:
        return 1, "需作者确认"
    return 2, "表达建议"


def parse_review_output(raw: str, chapter_text: str,
                        max_items: int = REVIEW_MAX_ITEMS) -> tuple[list[dict], str]:
    """把「分类|原句|依据|建议」逐行解析成结构化 items。

    返回 (items, warning)。warning 非空 = 模型没按格式给，调用方返回
    ok:true + items:[] + warning（不 500），并留一行日志。
    """
    items: list[dict] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        cells = [c.strip() for c in line.split("|")]
        # 容忍模型仍用 Markdown 表格：去掉首尾空单元格
        while cells and not cells[0]:
            cells.pop(0)
        while cells and not cells[-1]:
            cells.pop()
        if len(cells) < 3:
            continue
        if all(_MD_SEP_CELL.fullmatch(c or "") for c in cells[:3]):
            continue  # 表格分隔行 |---|---|
        if cells[0] in ("分类", "类别") and ("原句" in cells[1] or "原文" in cells[1]):
            continue  # 表头行
        cat_i, cat = _norm_review_cat(cells[0])
        quote = _strip_quote_wrappers(cells[1])
        basis = cells[2].strip()
        suggest = cells[3].strip() if len(cells) > 3 else ""
        if not quote and not basis:
            continue
        related = [s.strip() for s in _QUOTED_IN_BASIS.findall(basis)]
        anchor = quote[:20]
        in_text = bool(quote) and quote in chapter_text
        if not in_text and anchor and anchor in chapter_text:
            in_text = True
        items.append({
            "idx": len(items),
            "cat": cat,
            "cat_i": cat_i,
            "quote": quote,
            "anchor": anchor,
            "basis": basis,
            "suggest": suggest,
            "related": related,
            "in_text": in_text,
        })
        if len(items) >= max_items:
            break
    warning = ""
    if not items:
        warning = "模型没有按「分类|原句|依据|建议」的格式返回，本次没有可展示的审稿条目"
    return items, warning


@router.post("/{book_id}/chapters/{number}/review")
async def review_chapter_route(
    book_id: str,
    number: int,
    body: ReviewIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章节级 AI 审稿：只读返回结构化问题，不改正文、不写文件、不自动采纳。

    - 入参 text 用编辑器当前正文（可含未保存修改），不走磁盘正文
    - 三类：0=明确冲突、1=需作者确认、2=表达建议；最多 8 条，不评分
    - quote 不在正文时 in_text=false，前端不高亮（anchor 为前 20 字定位串）
    """
    from server.services import llm_service, quota_service

    await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    text = body.text or ""
    if not text.strip():
        raise HTTPException(status_code=400, detail="章节正文为空，无法审稿")
    if len(text) > REVIEW_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"章节正文过长（{len(text)} 字，上限 {REVIEW_MAX_CHARS} 字），请分段审稿",
        )

    await quota_service.assert_quota(session, user)  # 与生成/改写同一额度闸门

    asset = get_prompt("review.chapter")
    max_items = max(1, min(int(body.max_items or REVIEW_MAX_ITEMS), REVIEW_MAX_ITEMS))
    prompt = asset.render(text=text, max_items=max_items)

    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
    temp = await llm_service.resolve_temperature_for_role(user.id, "qc")
    t0 = time.perf_counter()
    r = llm_service._chat("qc", [{"role": "user", "content": prompt}],
                          max_tokens=4000, model=qc_model, allow_web=False,
                          temperature=temp)
    latency = round(time.perf_counter() - t0, 1)
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=f"审稿失败：{r.get('error') or '模型无返回'}")

    raw = llm_service.strip_code_fence(r.get("text") or "")
    items, warning = parse_review_output(raw, text, max_items)
    if warning:
        # 留一行可定位原因；不回显整段正文，不带密钥/路径
        _log.warning(
            "审稿输出无法解析：model=%s raw_len=%d head=%r",
            r.get("model") or "?", len(raw), (raw[:60].replace("\n", " ") or "（空）"),
        )
    out = {
        "ok": True,
        "items": items,
        "latency": latency,
        "model": r.get("model"),
        "prompt": _prompt_meta(asset),
    }
    if warning:
        out["warning"] = warning
    return out
