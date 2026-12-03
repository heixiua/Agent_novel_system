"""路由层幂等 E2E：同一生成请求提交两次，第二次命中缓存不调 LLM。

用 TestClient + monkeypatch，不真调模型、不真写正式章节。
"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient
from sqlalchemy import select

from lib.db import get_session_factory
from lib.models import Book, User
from server.app import app
from server.services import llm_service, idempotency_service as idem
from server.services import gate_service

idem.reset_for_test()

# --- monkeypatch：不调真 LLM ---
call_count = {"n": 0}

def fake_gen(ctx, instruction="", model=""):
    call_count["n"] += 1
    return {"ok": True, "text": f"测试正文第{call_count['n']}次", "model": model or "fake"}

def fake_check(ctx, draft, model=""):
    return {"ok": True, "pass": True, "issues": [], "p1_count": 0, "p2_count": 0}

llm_service.generate_chapter = fake_gen
llm_service.check_chapter = fake_check
gate_service.run_all = lambda **kw: {"all_available": False, "results": {}, "problems": []}

client = TestClient(app)
fails = []

def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)

# --- 登录 ---
r = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
check("登录", r.status_code == 200, f"status={r.status_code}")
token = r.json()["access_token"]
H = {"Authorization": f"Bearer {token}"}

# --- 找一本测试书 ---
factory = get_session_factory()
import asyncio
async def find_book():
    async with factory() as s:
        u = (await s.execute(select(User).where(User.username == "admin"))).scalar_one()
        b = (await s.execute(select(Book).where(Book.owner_id == u.id))).scalars().first()
        return b.id if b else ""
book_id = asyncio.run(find_book())
check("有测试书", bool(book_id), f"book={book_id}")

BODY = {"instruction": "幂等集成测试专用指令", "check": False}
url = f"/api/books/{book_id}/chapters/1/generate"

# --- 第一次：真调（fake_gen）---
call_count["n"] = 0
r1 = client.post(url, json=BODY, headers=H)
check("第一次生成 200", r1.status_code == 200, f"status={r1.status_code} body={str(r1.text)[:200]}")
check("第一次调用 LLM 1 次", call_count["n"] == 1, f"n={call_count['n']}")
check("第一次非回放", not r1.json().get("idempotent_replay"), str(r1.json().get("idempotent_replay")))

# --- 第二次：同样请求 → 命中缓存 ---
r2 = client.post(url, json=BODY, headers=H)
check("第二次生成 200", r2.status_code == 200, f"status={r2.status_code}")
check("第二次未调 LLM", call_count["n"] == 1, f"n={call_count['n']}")
check("第二次回放标记", r2.json().get("idempotent_replay") is True, str(r2.json().get("idempotent_replay")))
check("回放同一 task_id", r2.json().get("task_id") == r1.json().get("task_id"),
      f"{r2.json().get('task_id')} vs {r1.json().get('task_id')}")

# --- 第三次：改指令 → 不命中，重新调 LLM ---
BODY2 = dict(BODY, instruction="幂等集成测试专用指令-改")
r3 = client.post(url, json=BODY2, headers=H)
check("改指令 200", r3.status_code == 200, f"status={r3.status_code}")
check("改指令重新调 LLM", call_count["n"] == 2, f"n={call_count['n']}")
check("改指令非回放", not r3.json().get("idempotent_replay"), str(r3.json().get("idempotent_replay")))

print(f"\n=== {13 - len(fails)}/13 PASS ===")
idem.reset_for_test()
sys.exit(1 if fails else 0)
