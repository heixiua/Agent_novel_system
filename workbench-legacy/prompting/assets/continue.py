"""continue 家族：定向续写 prompt（O9，2026-11-30）

借鉴马良四种续写意图，但按我们的铁律改造：
- 禁编造：硬设定/年号照抄上游，禁推算；不确定标"待定"。
- 防失忆：把 memory_guard 的伏笔/禁重复/基线清单注入，回收伏笔有据可依。
- 不打分不空评，直接产出可粘贴的正文续写。
"""
from ..registry import PromptAsset, register

_HEAD = """你是小说写手，按【续写意图】从【已有正文】的结尾接着写。
铁律（违反即失败）：
1. 硬设定（年号/人名/地名/物件/身份）照抄【已知事实】，严禁推算或改写；上游没给的标"待定"，不许编。
2. 不重复【禁重复清单】里已写过的事实；不违反【状态基线】。
3. 只写正文，不写解释、不打分、不加标题。
4. 篇幅按用户要求，语言风格贴住原文。

【已有正文结尾】
{tail}

【已知事实 / 状态基线】
{baseline}

【禁重复清单】
{no_repeat}

【伏笔账（可回收的线索）】
{foreshadow}

【续写意图】
"""

_INTENTS = {
    "direct": "直接顺着当前场景往下写。落在一个具体动作或决定上，不要悬在半空。",
    "recycle": "让上文已埋下的一条旧线索在本章派上用场——从【伏笔账】里选一条最合适的，自然地回收或推进它，不要生硬点破。",
    "opponent": "转到对手视角写他的下一步：他知道了什么、打算怎么做、和主角的行动如何撞上。不要替主角做决定。",
    "reference": "参考【参考作品片段】的节奏/结构（不是抄句子）接着写：学习它如何推进冲突，但人物、设定、年号全用本书的。",
}


def build_continue(intent: str = "direct", tail: str = "", baseline: str = "",
                   no_repeat: str = "", foreshadow: str = "", reference: str = "") -> str:
    instr = _INTENTS.get(intent, _INTENTS["direct"])
    ref_block = f"\n【参考作品片段（仅学节奏，禁抄句子/设定）】\n{reference}\n" if reference else ""
    return (_HEAD.format(tail=tail or "（空）", baseline=baseline or "（无）",
                         no_repeat=no_repeat or "（无）", foreshadow=foreshadow or "（无）")
            + instr + ref_block)


register(PromptAsset(
    id="continue.directed", version="1.0.0", task_type="continue", family="continue",
    description="四种定向续写：直接/回收伏笔/对手下一步/参考作品（禁编造+防失忆）",
    build=build_continue,
))
