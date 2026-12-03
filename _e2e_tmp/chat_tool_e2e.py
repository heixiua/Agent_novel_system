"""会话工具调用 E2E：发"续写"消息 → AI 调 continue_chapter 工具 → 返回候选 tool 消息。"""
import pathlib, httpx

BASE = "http://127.0.0.1:8770/api"
BID = "aa7bae98325e482a87723c29f1887986"
CH = pathlib.Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\library\我在南梁写死法\chapters\第01章.md")
orig = CH.read_text(encoding="utf-8")
ok = lambda n, c, e="": print(f"{'PASS' if c else 'FAIL'} {n}" + (f" | {e}" if e else ""))

c = httpx.Client(base_url=BASE, timeout=300)
login = c.post("/auth/login", json={"username": "admin", "password": "admin"}).json()
c.headers["Authorization"] = "Bearer " + login["access_token"]

r = c.post(f"/books/{BID}/chat/sessions", json={
    "title": "工具调用E2E", "materials": {"chapter": 1, "draft_text": orig[:1500]},
}).json()
sid = r["session_id"]
ok("建会话", r.get("ok") is True)

msg = "用冲突意图帮我续写这一段，调用续写工具就行，不要直接改文件。"
r = c.post(f"/books/{BID}/chat/sessions/{sid}/messages", json={"content": msg}).json()
ok("发消息成功", r.get("ok") is True, f"model={r.get('model')}")
tr = r.get("tool_result") or {}
ok("AI 触发工具调用", tr.get("ok") is True, f"tool={tr.get('tool')} error={tr.get('error','')}")
tm = tr.get("message", {})
ok("返回 tool 消息含候选", tm.get("role") == "tool" and "候选" in tm.get("content", ""),
   f"content_preview={tm.get('content','')[:60].replace(chr(10),' ')}")

# 详情里确认有 user/assistant/tool 三类
det = c.get(f"/books/{BID}/chat/sessions/{sid}").json()
roles = [m["role"] for m in det["messages"]]
ok("会话含三类消息", set(roles) >= {"user", "assistant", "tool"}, str(roles))

# 未落盘确认
ok("正文未被自动修改", CH.read_text(encoding="utf-8") == orig)
print("DONE")
