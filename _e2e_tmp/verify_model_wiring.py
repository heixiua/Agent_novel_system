"""验证：writer/qc 模型配置正确透传到 _chat 的三个生成函数。

不真调 LLM —— monkeypatch llm_service._chat 捕获参数。
在 backend 目录下用 .venv python 运行。
"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from server.services import llm_service as L

captured = []

def fake_chat(role, messages, max_tokens=8000, timeout=300, model=""):
    captured.append({"role": role, "model": model, "max_tokens": max_tokens})
    # 每个函数对返回格式要求不同，按 role 造最小可用响应
    if role == "qc":
        return {"ok": True, "text": '{"pass": true, "issues": []}'}
    if role == "writer":
        # generate_chapter 要纯文本；continue_at_cursor 要候选数组
        if max_tokens == 5000:
            return {"ok": True, "text": '[{"label":"A","content":"候选甲"},{"label":"B","content":"候选乙"}]'}
        return {"ok": True, "text": "正文正文正文", "model": model}
    return {"ok": True, "text": "", "model": model}

L._chat = fake_chat

CTX = {"parts": []}

fails = []

def check(name, got, expect):
    ok = got == expect
    print(f"{'PASS' if ok else 'FAIL'} {name}: got={got!r} expect={expect!r}")
    if not ok:
        fails.append(name)

# 1) generate_chapter 透传 model
captured.clear()
L.generate_chapter(CTX, "指令", model="Qwen3-27B")
check("generate_chapter.model", captured[-1]["model"], "Qwen3-27B")
check("generate_chapter.role", captured[-1]["role"], "writer")

# 2) check_chapter 透传 model
captured.clear()
L.check_chapter(CTX, "草稿正文", model="agnes-3.0-flash")
check("check_chapter.model", captured[-1]["model"], "agnes-3.0-flash")
check("check_chapter.role", captured[-1]["role"], "qc")

# 3) continue_at_cursor 透传 model
captured.clear()
L.continue_at_cursor(CTX, "continue", "前文", "后文", model="Qwen3-27B")
check("continue_at_cursor.model", captured[-1]["model"], "Qwen3-27B")
check("continue_at_cursor.role", captured[-1]["role"], "writer")

# 4) 不传 model 时为空串（回落默认链）
captured.clear()
L.generate_chapter(CTX)
check("generate_chapter 默认空 model", captured[-1]["model"], "")

print(f"\n=== {4*2 - len(fails)}/{4*2} PASS ===")
sys.exit(1 if fails else 0)
