"""extract 家族：提取类 prompt（从正文提取事实/人物状态/伏笔）

迁移自 tools/memory_extract.py 的思路（2026-11-30 收进注册制）。
"""
from ..registry import PromptAsset, register

_EXTRACT_FACTS = """你是小说事实账提取员。从给定的一章正文里，提取**已经发生、不可逆**的事实。

只提取这四类，其他一律不要：
1. 人物状态变化：谁变成了什么样（受伤/升职/知道某事/失去某物）
2. 位置变化：谁从哪到哪
3. 物品流转：某物从谁手里到谁手里
4. 关系变化：谁和谁的关系变了（结盟/决裂/欠债）

铁律：
- 只记**正文里明确写出来的**，不推断、不补充"应该是"
- 不记"计划要做的事"——写前指令不等于已发生
- 每条必须附原文引句
- 没有变化就输出"本章无事实变化"

输出格式（每行一条）：
人物状态 | 沈砚 | 膝盖受伤 | 原文："膝头这才慢慢回过血来"
"""

register(PromptAsset(
    id="extract.facts", version="1.0.0", task_type="extract", family="extract",
    description="从正文提取不可逆事实（只记已发生，不记计划）",
    build=lambda: _EXTRACT_FACTS,
))
