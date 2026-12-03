"""端到端实测：网页通道真实发消息并取回回复。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import web_ai_client as W

print("=== check_connection ===", flush=True)
print(W.check_connection("doubao"), flush=True)

print("\n=== ask 真实提问 ===", flush=True)
r = W.ask("请只回复四个字：通道已通", site_id="doubao", timeout=120)
print("ok:", r.get("ok"), flush=True)
print("text:", repr(r.get("text"))[:300], flush=True)
print("tier:", r.get("tier_used"), "elapsed:", r.get("elapsed"), "saw_busy:", r.get("saw_busy"), flush=True)
print("error:", r.get("error"), flush=True)
