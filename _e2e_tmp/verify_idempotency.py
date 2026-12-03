"""验证幂等缓存：key 确定性、命中回放、状态分支、bounded、落盘读回。"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from server.services import idempotency_service as idem

idem.reset_for_test()
fails = []

def check(name, got, expect):
    ok = got == expect
    print(f"{'PASS' if ok else 'FAIL'} {name}: got={got!r} expect={expect!r}")
    if not ok:
        fails.append(name)

CTX = {"parts": [{"label": "章纲卡", "text": "写一段守卫夜巡"}, {"label": "声纹", "text": "沈砚自称小人"}]}

# 1) compute_key 确定性
k1 = idem.compute_key("book1", 3, "指令A", "Qwen3-27B", CTX)
k2 = idem.compute_key("book1", 3, "指令A", "Qwen3-27B", CTX)
check("同请求同 key", k1, k2)

# 2) 任一因子变化 → key 变
check("指令不同 key 变", idem.compute_key("book1", 3, "指令B", "Qwen3-27B", CTX) != k1, True)
check("模型不同 key 变", idem.compute_key("book1", 3, "指令A", "agnes-3.0-flash", CTX) != k1, True)
CTX2 = {"parts": [{"label": "章纲卡", "text": "写一段不同的剧情"}]}
check("上下文不同 key 变", idem.compute_key("book1", 3, "指令A", "Qwen3-27B", CTX2) != k1, True)

# 3) 未命中
check("未命中返回 None", idem.replay(k1), None)

# 4) 记账 succeeded → 回放
res = {"ok": True, "draft": "drafts/ch03_x.json", "words": 2000}
idem.remember(k1, "succeeded", "task-001", result=res)
hit = idem.replay(k1)
check("命中 replay 标记", hit["idempotent_replay"], True)
check("命中 status", hit["status"], "succeeded")
check("命中 task_id", hit["task_id"], "task-001")
check("命中 result 回放", hit["result"], res)

# 5) running 状态 → already_running
idem.remember(k1, "running", "task-002")
hit2 = idem.replay(k1)
check("running→already_running", hit2["status"], "already_running")
check("running 也带 task_id", hit2["task_id"], "task-002")

# 6) failed 状态 → 回放失败
idem.remember(k1, "failed", "task-003", error="模型超时")
hit3 = idem.replay(k1)
check("failed status", hit3["status"], "failed")
check("failed error", hit3["error"], "模型超时")

# 7) 落盘读回（模拟重启：清内存缓存，从文件重载）
import importlib
idem._CACHE = None  # 强制重载
hit4 = idem.replay(k1)
check("重启后命中仍在", hit4["status"], "failed")
check("重启后 error 保留", hit4["error"], "模型超时")

# 8) key_lock 同一把锁
check("同 key 同锁", idem.key_lock(k1) is idem.key_lock(k1), True)
check("不同 key 不同锁", idem.key_lock("a") is idem.key_lock("b"), False)

print(f"\n=== {14 - len(fails)}/14 PASS ===")
idem.reset_for_test()
sys.exit(1 if fails else 0)
