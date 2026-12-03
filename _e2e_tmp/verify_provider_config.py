"""验证 providers.json 的 web_gateway 配置 + 模型能否折成 tier。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)


d = json.load(open(ROOT / "engine/config/providers.json", encoding="utf-8-sig"))
check("JSON 合法", True)
check("web_gateway 存在", "web_gateway" in d["providers"])

w = d["providers"]["web_gateway"]
check("模型 16 个", len(w["models"]) == 16, str(len(w["models"])))
check("surface 5 平台", len(w["surface"]) == 5, str(list(w["surface"])))
check("howto 有步骤", len(w["howto"]) >= 4, str(len(w["howto"])))
check("cantrust 免登录", w["surface"]["cantrust-web"]["need_login"] is False)
check("kimi 需登录", w["surface"]["kimi-web"]["need_login"] is True)

# 模型 → tier 映射
from server.services import llm_service as L

for m in ("kimi-k3", "deepseek-chat", "GLM-5.3", "ct-glm-5.3-flash", "qwen3.7-plus"):
    t = L._tier_for_model(m)
    ok = bool(t) and t[0]["name"] == "web_gateway" and "8770" in t[0]["base"]
    check(f"映射 {m}", ok, f"tier={t[0]['name'] if t else None} base={t[0]['base'] if t else None}")

# 未启用时的行为：env 为空应返回 None
import os

os.environ.pop("WEBAI2API_KEY", None)
t = L._tier_for_model("kimi-k3")
check("无 key 仍能折 tier（key 由 api_client 解析 env）", bool(t))

print(f"\n=== {13 - len(fails)}/13 PASS ===")
sys.exit(1 if fails else 0)
