"""一键开书附属资产：数字骨架（numbers.json）与角色口气样本兜底。

阶段28 从 book_bootstrap_content 拆出，避免单文件超 1300 行硬阈值。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


# ---------- 缺口① canon/numbers.json 最小骨架 ----------

_NUMBER_TOKEN_RE = re.compile(
    r"[〇零一二两三四五六七八九十百千万半0-9]+(?:两|钱|分|厘|文|斗|升|石|块|页|板|日|天|月|年)"
)


def number_facts_from_text(text: str, source: str, start: int = 1) -> tuple[list[dict], int]:
    """从价目表/口径表/章纲卡里抽金额、数量、日期字面，做成最小 facts 骨架。

    只做机械抽取，不做换算、不猜出处；抽不到就返回空列表，让文件存在但 facts=[]。
    """
    facts: list[dict] = []
    seen: set[str] = set()
    idx = start
    for line in (text or "").splitlines():
        tokens = [t for t in _NUMBER_TOKEN_RE.findall(line) if len(t) >= 2]
        if not tokens:
            continue
        label = ""
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and not re.match(r"^[-:]+$", cells[0]):
                label = cells[0][:16]
        for tok in tokens:
            if tok in seen:
                continue
            seen.add(tok)
            key = label or tok
            facts.append({
                "key": f"{key}#{idx}" if any(f["key"] == key for f in facts) else key,
                "value": tok,
                "aliases": [tok],
                "source": source,
            })
            idx += 1
        if len(facts) >= 40:
            break
    return facts[:40], idx


def build_numbers_json(book_name: str, world: dict | None, card: dict | None = None) -> str:
    """一键开书的数字门禁真源最小骨架（阶段28 缺口①）。

    结构对齐旧书 canon/numbers.json：facts / aliases / forbidden。
    数字来源：世界观里的价目与道具、口径表（工食银等）+ 第 1 章章纲卡提到的数字。
    """
    world = world or {}
    facts: list[dict] = []
    idx = 1
    for text, source in (
        (str(world.get("price_md") or ""), "canon/价目与道具.md"),
        (str(world.get("canon_md") or ""), "canon/口径表.md"),
        (str((card or {}).get("chapter_card_md") or ""), "outlines/02_章纲卡/第01章.md"),
    ):
        part, idx = number_facts_from_text(text, source, idx)
        facts.extend(part)
    dedup: list[dict] = []
    seen_vals: set[str] = set()
    for f in facts:
        if f["value"] in seen_vals:
            continue
        seen_vals.add(f["value"])
        dedup.append(f)
    data = {
        "book": book_name,
        "generated_by": "book_bootstrap.write_numbers_skeleton",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "一键开书自动提取：价目与道具.md + 口径表.md + 第01章章纲卡.md（最小骨架，不做换算）",
        "facts": dedup,
        "aliases": {},
        "forbidden": [],
        "note": "自动生成的最小数字骨架：只抽金额/数量/日期字面，待人审补别名与禁用值；抽不到时 facts 为空数组但文件必须存在。",
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def write_numbers_file(root: Path, book_name: str, world: dict | None, card: dict | None,
                       write_fn: Callable[..., None], node: str = "world") -> dict[str, str]:
    """写/更新 canon/numbers.json，返回 {相对路径: 内容}；写盘走调用方的读回校验函数。"""
    text = build_numbers_json(book_name, world, card)
    rel = "canon/numbers.json"
    write_fn(Path(root) / rel, text, node=node)
    return {rel: text}


# ---------- 缺口③ 角色 voice_samples 兜底 ----------

VOICE_SAMPLE_TEMPLATES: dict[str, tuple[str, str, str]] = {
    "protagonist": ("先把数摆平，再说话。", "这笔账，我记着。", "规矩我认，亏我不吃。"),
    "rival": ("这事，不难办。", "账上的数，你回去想清楚。", "本官只看册面。"),
    "ally": ("你说，我跑。", "这活儿，得加钱。", "行，我去。"),
    "functional": ("不晓得。", "该我递的，我递到了。", "这事别问我。"),
}


def _sample_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "；".join(_sample_text(x) for x in v if _sample_text(x))
    return str(v).strip()


def voice_role_key(role: str, is_protagonist: bool = False) -> str:
    """按角色定位归类声纹角色键（主角/对手/同伴/功能）。"""
    r = _sample_text(role)
    if is_protagonist or "主角" in r:
        return "protagonist"
    if any(k in r for k in ("对手", "反派", "主敌", "敌人")):
        return "rival"
    if any(k in r for k in ("同伴", "盟友", "搭档", "朋友")):
        return "ally"
    return "functional"


def normalize_voice_samples(raw: Any, role: str, is_protagonist: bool = False) -> list[str]:
    """阶段28 缺口③：每个角色保证 3 句正面口气样本；模型缺字段/不足时按角色档兜底。"""
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        items = re.split(r"[\n;；]+", raw)
    else:
        items = []
    vals: list[str] = []
    for x in items:
        t = _sample_text(x).strip("\"'“”「」 ")
        if t and t not in vals:
            vals.append(t)
        if len(vals) >= 3:
            break
    key = voice_role_key(role, is_protagonist)
    for t in VOICE_SAMPLE_TEMPLATES[key]:
        if len(vals) >= 3:
            break
        if t not in vals:
            vals.append(t)
    return vals[:3]