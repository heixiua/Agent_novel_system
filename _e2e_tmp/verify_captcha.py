"""验证：验证码检测与等待逻辑（不依赖真实站点也能测）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

import web_ai_client as W

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)


# 1) 函数存在
check("verification_visible 存在", callable(getattr(W, "verification_visible", None)))
check("wait_verification 存在", callable(getattr(W, "wait_verification", None)))
check("bring_to_front 存在", callable(getattr(W, "bring_to_front", None)))

# 2) 超时常量照 Nove（15 分钟）
check("超时=15分钟", W.VERIFICATION_TIMEOUT == 15 * 60, f"{W.VERIFICATION_TIMEOUT}s")

# 3) 通用选择器覆盖 Nove 的关键项
sel = W.VERIFICATION_SELECTORS
for key in ("captcha_container", "captcha_verify_container", "challenges.cloudflare.com",
            "challenge-running", "verifycenter"):
    check(f"选择器含 {key}", key in sel)

# 4) 豆包站点配置有 verification
check("doubao 有 verification 配置", "verification" in W.SITES["doubao"])

# 5) 用假页面测 verification_visible 的签名兼容（site 可选）
class FakePage:
    def evaluate(self, js):
        return False
    def locator(self, s):
        raise RuntimeError("no element")

fp = FakePage()
check("无验证码时返回 False", W.verification_visible(fp) is False)
check("传 site 不报错", W.verification_visible(fp, W.SITES["doubao"]) is False)

# 6) 函数签名含 site 参数
import inspect
sig = inspect.signature(W.wait_verification)
check("wait_verification 有 site 参数", "site" in sig.parameters, str(list(sig.parameters)))

# 7) clean_answer 仍正常（回归）
check("clean_answer 回归", W.clean_answer("内容\n免费\n今天 19:24") == "内容")

print(f"\n=== {11 - len(fails)}/11 PASS ===")
sys.exit(1 if fails else 0)
