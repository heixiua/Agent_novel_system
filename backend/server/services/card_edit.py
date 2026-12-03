"""章纲卡的分段读写（字段级编辑，只替换目标 section，不重建整篇）。

为什么不用"整篇重建"：
- 2026-11-30 踩过：整篇重建丢 673 字节
- 章纲卡里有很多「非结构化尾巴」（引用说明、注释、表格），重建就没了

核心：定位 `## 标题` 到下一个 `## ` 之间的字节区间，只替换这一段。
"""
from __future__ import annotations

import re

# 章纲卡的标准段（顺序即写入顺序，缺失的段会按此补）
CARD_SECTIONS: list[tuple[str, str]] = [
    ("一、章节作用", "本章在全书中承担的作用（立人设/推进主线/埋钩子）"),
    ("二、章节梗概", "写手可复述的事实链，不是文句"),
    ("三、给写手的硬规则", "违反即退的规则（金手指纪律/制度刑罚/声纹/语气禁区/硬指标）"),
    ("四、场景拍", "逐拍写手指令，每拍有明确动作与预算"),
    ("五、伏笔", "本章要埋/要收的伏笔"),
    ("六、元数据", "suspense / turn / beat_budgets 等结构化字段"),
]

_H2 = re.compile(r"^##\s+(.+?)\s*$", re.M)


def split_sections(text: str) -> list[dict]:
    """把卡切成 [{title, body, start, end}]，start/end 是字符偏移（含标题行）。

    首个 `## ` 之前的内容（大标题、引言块）单独作为 head。
    """
    marks = [(m.start(), m.end(), m.group(1)) for m in _H2.finditer(text)]
    out: list[dict] = []
    for i, (s, e, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = text[e:end]
        out.append(
            {
                "title": title,
                "body": body.strip("\n"),
                "start": s,
                "end": end,
            }
        )
    return out


def get_head(text: str) -> str:
    """第一个 `## ` 之前的部分（大标题 + 引言）。"""
    m = _H2.search(text)
    return text[: m.start()] if m else text


def find_section(text: str, key: str) -> dict | None:
    """按 key 模糊匹配 section（key 可以是「章节作用」而不必带「一、」）。"""
    secs = split_sections(text)
    for s in secs:
        if key in s["title"]:
            return s
    return None


def replace_section(text: str, key: str, new_body: str) -> str:
    """只替换目标 section 的正文，保留标题行与其他所有内容。"""
    sec = find_section(text, key)
    if sec is None:
        raise KeyError(f"找不到段：{key}（现有：{[s['title'] for s in split_sections(text)]}）")
    title_line = f"## {sec['title']}\n\n"
    new_sec = title_line + new_body.strip("\n") + "\n\n"
    return text[: sec["start"]] + new_sec + text[sec["end"] :]


def patch_fields(text: str, fields: dict[str, str]) -> tuple[str, list[str]]:
    """批量替换多个段，返回 (新全文, 已改段名列表)。

    **找不到的段名必须报错**（不静默跳过）——否则调用方以为改成功了，
    实际一字没改，是最难查的那类 bug（T3/T4）。
    替换按「从后往前」执行，避免偏移失效。
    """
    secs = split_sections(text)
    targets: list[tuple[dict, str]] = []
    missing: list[str] = []

    for key, val in fields.items():
        hit = None
        for s in secs:
            if key in s["title"]:
                hit = s
                break
        if hit is None:
            missing.append(key)
        else:
            targets.append((hit, val))

    if missing:
        existing = [s["title"] for s in secs]
        raise KeyError(f"找不到段：{missing}（现有段：{existing}）")

    out = text
    changed: list[str] = []
    for sec, val in sorted(targets, key=lambda x: x[0]["start"], reverse=True):
        title_line = f"## {sec['title']}\n\n"
        new_sec = title_line + val.strip("\n") + "\n\n"
        out = out[: sec["start"]] + new_sec + out[sec["end"] :]
        changed.append(sec["title"])
    return out, changed


def ensure_sections(text: str) -> tuple[str, list[str]]:
    """补齐缺失的标准段（只追加，不改已有内容）。返回 (新全文, 新增段名)。"""
    existing = [s["title"] for s in split_sections(text)]
    added: list[str] = []
    out = text.rstrip("\n") + "\n"
    for title, _hint in CARD_SECTIONS:
        if any(title.split("、")[-1] in e for e in existing):
            continue
        out += f"\n## {title}\n\n（待填）\n"
        added.append(title)
    return out, added


def structured_view(text: str) -> dict:
    """给前端的结构化视图：head + 每段 {title, body, subsections}。

    subsections 用于「三、给写手的硬规则」这类有 ### 子结构的段。
    """
    head = get_head(text)
    big = ""
    m = re.search(r"^#\s+(.+)$", head, re.M)
    if m:
        big = m.group(1).strip()

    secs = []
    for s in split_sections(text):
        subs = []
        for sm in re.finditer(r"^###\s+(.+?)\s*$", s["body"], re.M):
            subs.append(sm.group(1).strip())
        secs.append(
            {
                "key": s["title"],
                "title": s["title"],
                "body": s["body"],
                "subsections": subs,
                "chars": len(s["body"]),
            }
        )
    return {"big_title": big, "intro": head.replace(m.group(0), "").strip() if m else head.strip(), "sections": secs}
