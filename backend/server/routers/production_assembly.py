"""production 路由的纯装配工具：快照 / 指纹 / 文件读取 / 装配件。

从 production.py 拆出（2026-12-14 安全重构）。只做确定性计算，不碰路由。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.models import Book, User

# 装配预算（字节）。超出要显式告警，不静默截断。
DEFAULT_BUDGET = 32000

# 写入权限隔离：生成前后对 canon/outlines/bible/materials 拍快照比对。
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
        """统计字符串中的汉字个数。"""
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
        """返回列表中间值，空列表返回 0。"""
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
