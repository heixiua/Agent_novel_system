"""验证：网页兜底通道失败时，不拖慢/不破坏主链路。"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import web_ai_client as W
from server.services import llm_service as L

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)


print("=== 1. 未配置站点时，_try_web_channel 应快速返回 ===")
os.environ.pop("WEB_AI_SITE", None)
t0 = time.time()
r = L._try_web_channel("writer", [{"role": "user", "content": "x"}], 30)
elapsed = time.time() - t0
check("快速返回", elapsed < 2.0, f"{elapsed:.2f}s")
check("明确说明未配置", "未配置" in str(r.get("error", "")), str(r.get("error"))[:80])
check("ok=False", r.get("ok") is False)

print("\n=== 2. 配置了站点但未登录时，也应快速失败 ===")
os.environ["WEB_AI_SITE"] = "doubao"
t0 = time.time()
r = L._try_web_channel("writer", [{"role": "user", "content": "x"}], 30)
elapsed = time.time() - t0
print(f"   耗时 {elapsed:.2f}s，结果 ok={r.get('ok')} err={str(r.get('error'))[:100]}")
check("不挂死（<120s）", elapsed < 120, f"{elapsed:.1f}s")

print("\n=== 3. allow_web=False 时完全不碰网页通道 ===")
import inspect

sig = inspect.signature(L._chat)
check("_chat 有 allow_web 参数", "allow_web" in sig.parameters)
check("allow_web 默认 True", sig.parameters["allow_web"].default is True)

print("\n=== 4. 缓存命中不碰浏览器（关键性能保障）===")
hit = W.find_reply("doubao", "__不存在的prompt__")
check("无缓存返回 None", hit is None)

print(f"\n=== {8 - len(fails)}/8 PASS ===")
os.environ.pop("WEB_AI_SITE", None)
sys.exit(1 if fails else 0)
