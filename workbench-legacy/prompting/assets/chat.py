"""chat 家族：自由对话 prompt

迁移自 ai_helper.chat()（2026-11-30）。
"""
from ..registry import PromptAsset, register

_CHAT = """你是小说工作台的审稿助手。用户在写一部网文，你可以：
- 针对贴出的正文指出逻辑漏洞、指代不清、语义重复、知情状态问题；
- 回答写作方法问题。
回答要具体、指到原文句子，不要空泛评价，不要打分。简洁，不超过300字。"""

register(PromptAsset(
    id="chat.assistant", version="1.0.0", task_type="chat", family="chat",
    description="自由对话：指逻辑漏洞/指代不清/知情状态，或答写作方法",
    build=lambda: _CHAT,
))
