# -*- coding: utf-8 -*-
"""book_rules.py — 题材/书的专属写作约束（2026-11-11）

问题：hermes_pipeline 的 prompt 里硬编码了《驿路残影》的约束，例如
    「本书主调是制度压迫下的宿命悲剧，不是动作惊悚文」
    「残影 = 瞥见已被杀死的可能，停下即失效」
换任何题材（现代爽文）都会被这套禁令污染，等于每开一本书都要改代码。

做法：把这些**题材相关**的约束抽到书目录下的文件，prompt 只留通用铁律。
    <书>/.agent/writing_rules.md   ← 题材约束（人/调研 Agent 可编辑）
    <书>/.agent/genre_profile.json ← 结构化开关（调性/爽点/禁区）

好处：
  1. 开新书不用改代码，只改这本书的配置文件
  2. 调研 Agent 或作家 Agent 也能写这个文件（他们比我更懂题材）
  3. prompt 变干净了，不会串到别的书
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

# 题材预设：只放**结构性开关**，具体文风由 writing_rules.md 描述
GENRE_PROFILES: Dict[str, dict] = {
    "power-fantasy": {
        "label": "爽文 / 系统流 / 都市异能",
        "main_tone": "爽感优先，主角靠能力/系统推进，读者要「爽」而不是「惨」",
        "ability_rule": "主角的能力/系统可以主动使用、可以成长、可以用于决策",
        "forbid_combat": False,      # 爽文要打
        "forbid_decision_by_ability": False,
        "extra_bans": [
            "禁止大段心理描写（爽文读者会跳过）",
            "禁止超过 80 字的纯环境描写",
            "禁止连续两章没有爽点",
            "禁止主角犹豫超过 2 句",
        ],
    },
    "tragedy": {
        "label": "悲剧 / 历史 / 宿命向",
        "main_tone": "制度压迫下的宿命悲剧，靠人物选择与代价推进",
        "ability_rule": "能力有严格代价与触发条件，且不能用于取巧",
        "forbid_combat": True,
        "forbid_decision_by_ability": True,
        "extra_bans": [
            "禁止把能力写成预知/读心/验伪工具",
            "禁止主角靠顿悟变强",
            "禁止巧合解围",
        ],
    },
    "suspense": {
        "label": "悬疑 / 推理",
        "main_tone": "信息差驱动，读者与主角同步或略超前地解谜",
        "ability_rule": "超自然元素若有，必须受限且不能直接给答案",
        "forbid_combat": False,
        "forbid_decision_by_ability": True,
        "extra_bans": [
            "禁止反派一次性讲完整计划",
            "禁止关键线索凭空出现（必须前文埋过）",
        ],
    },
    "romance": {
        "label": "言情 / 情感",
        "main_tone": "情感张力优先，冲突来自关系与误会",
        "ability_rule": "能力设定为情感服务，不是主线",
        "forbid_combat": True,
        "forbid_decision_by_ability": True,
        "extra_bans": [
            "禁止靠巧合制造误会",
            "禁止工具人配角",
        ],
    },
}


def rules_path(book: str) -> Path:
    return bc.book_root(book) / ".agent" / "writing_rules.md"


def profile_path(book: str) -> Path:
    return bc.book_root(book) / ".agent" / "genre_profile.json"


def get_genre_profile(book: str) -> dict:
    """读书的题材开关：先看 genre_profile.json，再看 book.json 的 tone。"""
    p = profile_path(book)
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("key") in GENRE_PROFILES:
                return {**GENRE_PROFILES[d["key"]], **d}
        except (json.JSONDecodeError, OSError):
            pass
    # 退回 book.json 的 settings.tone
    try:
        import book_settings as bs
        tone = bs.get_settings(book).get("tone") or "tragedy"
    except Exception:
        tone = "tragedy"
    base = GENRE_PROFILES.get(tone) or GENRE_PROFILES["tragedy"]
    return {**base, "key": tone}


def get_writing_rules(book: str) -> str:
    """读本书的题材专属写作约束（markdown，可空）。"""
    p = rules_path(book)
    if not p.exists():
        return ""
    try:
        t = p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return t


def render_rules_block(book: str, max_chars: int = 2500) -> str:
    """渲染成 prompt 段：题材专属约束（如果没有就返回空串）。"""
    rules = get_writing_rules(book)
    if not rules:
        return ""
    if len(rules) > max_chars:
        rules = rules[:max_chars] + "\n…（后续省略）"
    return ("## 本书专属写作约束（题材层，与上面的通用铁律同级；冲突时以本题材为准）\n"
            + rules)


def ensure_template(book: str, preset: str = "tragedy") -> Path:
    """给书生成一份写作约束模板（若不存在）。供建书/切换预设时调用。"""
    prof = GENRE_PROFILES.get(preset) or GENRE_PROFILES["tragedy"]
    rules = rules_path(book)
    rules.parent.mkdir(parents=True, exist_ok=True)
    if not rules.exists():
        bans = "\n".join(f"- {b}" for b in prof.get("extra_bans", []))
        rules.write_text(
            f"""# 本书写作约束（题材层）

> 这个文件是**这本书专属**的。换题材就改这里，不用改代码。
> 通用铁律（视角/去 AI 味/标点）不在这里，那些在 01_代码/codex_config/ 里。

## 主调
{prof['main_tone']}

## 能力/系统规则
{prof['ability_rule']}

## 题材专属禁令
{bans}

## 写作提示（自由补充，写完删掉这行示例）
- 例：主角每次使用能力必须有可感知的代价
- 例：每章结尾留一个具体动作钩子，不要总结式收尾
""",
            encoding="utf-8")

    pf = profile_path(book)
    if not pf.exists():
        pf.write_text(json.dumps({"key": preset, **prof}, ensure_ascii=False,
                                 indent=1), encoding="utf-8")
    return rules


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    bk = sys.argv[1] if len(sys.argv) > 1 else "驿路残影"
    prof = get_genre_profile(bk)
    print(f"《{bk}》题材: {prof.get('label')}")
    print(f"  主调: {prof.get('main_tone')}")
    print(f"  禁战斗: {prof.get('forbid_combat')} | "
          f"禁能力决策: {prof.get('forbid_decision_by_ability')}")
    print(f"  约束文件: {rules_path(bk)} (存在={rules_path(bk).exists()})")
    rb = get_writing_rules(bk)
    print(f"  约束内容: {len(rb)} 字")
