"""验证：web_gateway 的模型是否出现在设置面板候选清单里。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from server.routers import user_settings

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)


cat = user_settings._load_model_catalog()
models = [m["model"] for m in cat["models"]]
print(f"候选清单共 {len(models)} 个模型")
print("按 provider 分组：")
by_prov = {}
for m in cat["models"]:
    by_prov.setdefault(m["provider"], []).append(m["model"])
for p, ms in by_prov.items():
    print(f"  {p}: {len(ms)} 个 —— {ms[:3]}{'...' if len(ms) > 3 else ''}")

check("web_gateway 已进入候选", "web_gateway" in by_prov, str(list(by_prov)))
if "web_gateway" in by_prov:
    check("web_gateway 模型数 16", len(by_prov["web_gateway"]) == 16, str(len(by_prov["web_gateway"])))
    check("含 kimi-k3", "kimi-k3" in by_prov["web_gateway"])
    check("含 ct-glm-5.3-flash", "ct-glm-5.3-flash" in by_prov["web_gateway"])

check("roles 5 个", len(cat["roles"]) == 5, str(list(cat["roles"])))

print(f"\n=== {6 - len(fails)}/6 PASS ===")
sys.exit(1 if fails else 0)
