"""验证断点续跑端点：resume/retry/chain + 防重复分支 + 终态保护。"""
import sys
from pathlib import Path
BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient
from server.app import app

client = TestClient(app)
fails = []
def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond: fails.append(name)

r = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
check("登录", r.status_code == 200, f"status={r.status_code}")
H = {"Authorization": f"Bearer {r.json()['access_token']}"}

# 造一个失败任务（带 payload + checkpoint）
r = client.post("/api/tasks", json={
    "kind": "generate_chapter", "book_id": "testbook",
    "payload": {"chapter": 3, "instruction": "续跑测试"},
}, headers=H)
check("建任务", r.status_code == 200, f"status={r.status_code}")
tid = r.json()["task"]["id"]
client.patch(f"/api/tasks/{tid}", json={
    "status": "failed", "step": "draft", "progress": 45,
    "error": "模型超时", "checkpoint": {"draft": "drafts/ch03_x.json"},
}, headers=H)

# 1) running 任务不可续跑
r_run = client.post("/api/tasks", json={"kind": "x"}, headers=H)
rid = r_run.json()["task"]["id"]
r = client.post(f"/api/tasks/{rid}/resume", headers=H)
check("pending 不可续跑", r.status_code == 400, f"status={r.status_code}")

# 2) resume 失败任务
r = client.post(f"/api/tasks/{tid}/resume", headers=H)
check("resume 成功", r.status_code == 200, f"status={r.status_code} {str(r.text)[:150]}")
new_id = r.json().get("task", {}).get("id", "")
p = r.json().get("task", {}).get("payload", {})
check("继承 chapter", p.get("chapter") == 3, str(p))
check("记断点进度", p.get("_resume_at_progress") == 45, str(p.get("_resume_at_progress")))
check("记断点步骤", p.get("_resume_at_step") == "draft", str(p.get("_resume_at_step")))
check("链回原任务", p.get("_resume_of") == tid, str(p.get("_resume_of")))
check("新任务 pending", r.json()["task"]["status"] == "pending", r.json()["task"]["status"])

# 3) 防重复分支：再 resume 原任务应被拒
r = client.post(f"/api/tasks/{tid}/resume", headers=H)
check("重复续跑被拒", r.status_code == 400, f"status={r.status_code} {str(r.json())[:100]}")

# 4) chain 追溯
r = client.get(f"/api/tasks/{new_id}/chain", headers=H)
check("chain 200", r.status_code == 200, f"status={r.status_code}")
chain = r.json().get("chain", [])
check("chain 长度2", len(chain) == 2, f"len={len(chain)}")
check("chain[0]是原任务", chain[0]["id"] == tid if chain else False, str(chain[:1]))

# 5) retry 另一失败任务（独立，避免上面的分支限制）
r2 = client.post("/api/tasks", json={"kind": "y", "payload": {"a": 1}}, headers=H)
tid2 = r2.json()["task"]["id"]
client.patch(f"/api/tasks/{tid2}", json={"status": "failed", "progress": 10}, headers=H)
r = client.post(f"/api/tasks/{tid2}/retry", headers=H)
check("retry 成功", r.status_code == 200, f"status={r.status_code}")
rp = r.json().get("task", {}).get("payload", {})
check("retry 进度归零标记", rp.get("_resume_at_progress") == 0, str(rp))

print(f"\n=== {14 - len(fails)}/14 PASS ===")
sys.exit(1 if fails else 0)
