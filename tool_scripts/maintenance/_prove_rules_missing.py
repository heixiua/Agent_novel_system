"""证明 rules.yaml 缺失导致 world_check 多项检查静默失效。"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import world_check as wc

rules = wc.load_rules()
print("load_rules() 返回:", repr(rules))
print()
print("依赖 rules 的检查项，在 rules={} 时会检查什么：")
print("  worldview.forbidden_terms     ->", rules.get("worldview", {}).get("forbidden_terms", []))
print("  worldview.modern_forbidden    ->", rules.get("worldview", {}).get("modern_forbidden", []))
print("  style.forbidden_patterns      ->", rules.get("style", {}).get("forbidden_patterns", []))
print("  style.forbidden_emotional_... ->", rules.get("style", {}).get("forbidden_emotional_summaries", []))
print()

# 拿一段必然违规的文本喂进去：僵尸/手机/然后 全都有
dirty = (
    "林渊看见一只僵尸从手机里爬出来，\n\n"
    "他突然感到心中五味杂陈，嘴角勾起一抹弧度。\n\n"
    "然后他意识到，一切才刚刚开始。\n\n"
    "他心中涌起一股悲凉，感到十分绝望。\n"
)
issues = wc.check_forbidden_terms(dirty, rules)
print("check_forbidden_terms(含『僵尸』) 报出问题数:", len(issues), "（修复前为 0）")
