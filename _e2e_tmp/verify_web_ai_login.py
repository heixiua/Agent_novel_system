"""验证：登录判定准确性 + 未登录时 ask 是否明确报错。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import web_ai_client as W

print("=== check_connection（应正确判未登录）===")
print(W.check_connection("doubao"))

print("\n=== ask 未登录时应明确报错，不能静默 ===")
try:
    r = W.ask("测试", site_id="doubao", timeout=20)
    print("返回:", r)
except W.WebAIError as e:
    print("WebAIError（预期）:", str(e)[:120])

print("\n=== chat 包装应把错误转成 ok:False ===")
r = W.chat("writer", [{"role": "user", "content": "测试"}], site_id="doubao", timeout=20)
print("ok:", r.get("ok"), "| error:", str(r.get("error"))[:100], "| tier:", r.get("tier_used"))
