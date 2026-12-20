"""资产关系自动识别：LLM 抽取 + 机器校验去重。

为什么不纯用正则（2026-11-30 实测教训）：
- 宽松正则（同段+关系词）→ 28 条里大半是误报（把吴掌柜和皂隶判成"亲属"）
- 收紧正则（窗口40字）→ 误报少了，但"县令说"这类对白被当成"审问"，14 条冗余
- 纯文本匹配搞不定"谁对谁做了什么"，这是语义活 → 交给 LLM

机器的职责（T1：不靠 AI 自觉）：
1. 别名归一（LLM 可能写别名，机器映射回标准名）
2. 端点必须真实存在（防 LLM 编人物）
3. 证据必须是原文子串（防 LLM 编证据）
4. 去重（同一对+同一 label 只留一条）
5. 标记来源，便于人工复核
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# 允许的关系词（收敛范围，防 LLM 放飞）
ALLOWED_LABELS = {
    "雇主", "雇员", "东家", "伙计", "审问者", "被审", "上官", "下属",
    "父女", "母女", "父子", "母子", "兄弟", "姊妹", "亲属",
    "同僚", "对手", "仇敌", "恩人", "债主", "债务人", "师徒", "同乡",
}
MAX_LABEL_LEN = 6

# 语义等价组：同一组内的 label 视为同一种关系（2026-11-30 修幂等）
# 解决：LLM 第一次答"被审"、第二次答"审问者"，落库时方向不同就重复
LABEL_GROUPS: dict[str, str] = {
    "雇主": "雇佣",
    "东家": "雇佣",
    "雇员": "雇佣",
    "伙计": "雇佣",
    "审问者": "审问",
    "被审": "审问",
    "上官": "层级",
    "下属": "层级",
    "父女": "亲属",
    "母女": "亲属",
    "父子": "亲属",
    "母子": "亲属",
    "兄弟": "亲属",
    "姊妹": "亲属",
    "亲属": "亲属",
    "债主": "债务",
    "债务人": "债务",
    "仇敌": "敌对",
    "对手": "敌对",
}


def label_group(label: str) -> str:
    """把具体 label 归到语义组（用于去重，不改变存库的 label）。"""
    return LABEL_GROUPS.get(label, label)


def build_alias_map(canon_dir: Path) -> dict[str, str]:
    """别名 -> 标准名。来源：行为指纹.json 的 aliases + characters.json 的 id。"""
    m: dict[str, str] = {}
    fp = canon_dir / "行为指纹.json"
    if fp.is_file():
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
            for name, v in (d.get("characters") or {}).items():
                m[name] = name
                for al in (v.get("aliases") or []):
                    if isinstance(al, str) and len(al) >= 2:
                        m[al] = name
        except json.JSONDecodeError:
            pass
    cp = canon_dir / "characters.json"
    if cp.is_file():
        try:
            d = json.loads(cp.read_text(encoding="utf-8"))
            for ch in d.get("characters") or []:
                nm = str(ch.get("id") or "").strip()
                if nm:
                    m.setdefault(nm, nm)
        except json.JSONDecodeError:
            pass
    return m


def collect_chapter_texts(chapters_dir: Path, limit: int = 6, max_chars: int = 6000) -> list[dict]:
    """取前 N 章正文（每章截断到 max_chars，防 prompt 过大）。"""
    out: list[dict] = []
    for p in sorted(chapters_dir.glob("第*章.md"))[:limit]:
        m = re.search(r"第(\d+)章", p.name)
        if not m:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        out.append({"chapter": int(m.group(1)), "text": txt[:max_chars]})
    return out


def validate_and_normalize(
    raw: Any,
    alias_map: dict[str, str],
    chapter_texts: dict[int, str],
) -> tuple[list[dict], list[str]]:
    """机器校验：归一别名、验端点、验证据、去重、限 label。

    返回 (合格关系列表, 被拒原因列表)。
    """
    if not isinstance(raw, list):
        return [], [f"LLM 返回不是数组（{type(raw).__name__}）"]

    valid_names = set(alias_map.values())
    seen: set[tuple[str, str, str]] = set()
    ok: list[dict] = []
    rejected: list[str] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            rejected.append(f"[{i}] 不是对象")
            continue

        # 1) 端点归一（LLM 可能写别名）
        f_raw = str(item.get("from") or "").strip()
        t_raw = str(item.get("to") or "").strip()
        f = alias_map.get(f_raw, f_raw)
        t = alias_map.get(t_raw, t_raw)

        if f not in valid_names:
            rejected.append(f"[{i}] from 不在人物表：{f_raw}")
            continue
        if t not in valid_names:
            rejected.append(f"[{i}] to 不在人物表：{t_raw}")
            continue
        if f == t:
            rejected.append(f"[{i}] 自己指向自己：{f}")
            continue

        # 2) label 收敛
        label = str(item.get("label") or "").strip()
        if not label or len(label) > MAX_LABEL_LEN:
            rejected.append(f"[{i}] label 无效：{label!r}")
            continue
        if label not in ALLOWED_LABELS:
            rejected.append(f"[{i}] label 不在白名单：{label}")
            continue

        # 3) 证据必须是原文子串（防 LLM 编造）
        ev = str(item.get("evidence") or "").strip()
        ch = item.get("chapter")
        try:
            ch = int(ch)
        except (TypeError, ValueError):
            rejected.append(f"[{i}] chapter 无效：{item.get('chapter')!r}")
            continue
        src = chapter_texts.get(ch, "")
        if not ev:
            rejected.append(f"[{i}] 无证据")
            continue
        # 证据去掉引号和空白后比对，容忍标点差异
        def norm(s: str) -> str:
            """去除空白与标点引号，返回归一化文本。"""
            return re.sub(r"[\s「」『』\"'“”‘’。，、！？：；…—]", "", s)

        if src and norm(ev) not in norm(src):
            rejected.append(f"[{i}] 证据不是第{ch}章原文：{ev[:20]}")
            continue

        # 4) 去重（语义级：同一对人物 + 同一关系组 只留一条）
        #    2026-11-30 修：原来按 (from,to,label) 精确去重，LLM 换说法就会重复入库
        a, b = (f, t) if f <= t else (t, f)
        gkey = (a, b, label_group(label))
        if gkey in seen:
            continue
        seen.add(gkey)

        ok.append(
            {
                "from": f,
                "to": t,
                "label": label,
                "symmetric": bool(item.get("symmetric")),
                "evidence": ev,
                "chapter": ch,
                "source": "llm_extract",
            }
        )

    return ok, rejected
