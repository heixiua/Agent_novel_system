"""统一 AI 会话 E2E：建会话→发消息→ confirms 写→落盘→撤销→还原。UTF-8 稳。"""
import json, sys, pathlib, httpx

BASE = "http://127.0.0.1:8770/api"
BID = "aa7bae98325e482a87723c29f1887986"
CH = pathlib.Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\library\我在南梁写死法\chapters\第01章.md")
orig = CH.read_text(encoding="utf-8")
ok = lambda n, c, e="": print(f"{'PASS' if c else 'FAIL'} {n}" + (f" | {e}" if e else ""))

c = httpx.Client(base_url=BASE, timeout=240)
login = c.post("/auth/login", json={"username": "admin", "password": "admin"}).json()
c.headers["Authorization"] = "Bearer " + login["access_token"]

try:
    # 建会话（挂第1章 + 正文）
    r = c.post(f"/books/{BID}/chat/sessions", json={
        "title": "E2E测试会话",
        "materials": {"chapter": 1, "draft_text": orig[:1200]},
    }).json()
    sid = r["session_id"]
    ok("建会话", r.get("ok") is True, f"sid={sid}")

    # 发消息：明确要求生成一个写提议（在提议里附完整替换内容）
    msg = (
        "请把第1章正文末尾追加一句：‘他把手收回来，攥了一下。’"
        "你必须用 <<PROPOSE>> 块给出完整写操作提议："
        "op=write_chapter, target=chapters/第01章.md, content 为完整新正文（原文+这句），"
        "reason 简短。除了 PROPOSE 块，正文回复一句话说明即可。不要改其它文件。"
    )
    r = c.post(f"/books/{BID}/chat/sessions/{sid}/messages", json={"content": msg}).json()
    mid = r.get("message", {}).get("id")
    proposed = r.get("message", {}).get("proposed") or []
    ok("发消息返回", r.get("ok") is True, f"model={r.get('model')} rejected={len(r.get('rejected_proposals', []))}")
    print("   AI正文:", (r.get("message", {}).get("content") or "")[:100].replace("\n", " "))

    if proposed:
        p = proposed[0]
        ok("提议目标合法", p.get("target") == "chapters/第01章.md", p.get("target", ""))
        # 确认写入
        cf = c.post(f"/books/{BID}/chat/messages/{mid}/confirm").json()
        rid = cf.get("revert_id")
        ok("确认写入落盘", cf.get("ok") is True and CH.read_text(encoding="utf-8") == p["content"],
           f"written={cf.get('written_to')} backup={cf.get('backup')}")
        # 撤销
        if rid:
            ud = c.post(f"/books/{BID}/chat/reverts/{rid}/undo").json()
            ok("撤销还原原文件", ud.get("ok") is True and CH.read_text(encoding="utf-8") == orig,
               f"restored={ud.get('restored')}")
    else:
        ok("有写操作提议", False, "AI 未产出 PROPOSE 块（本次未测写入/撤销）")

    # 最终强制还原（防测试残留）
    if CH.read_text(encoding="utf-8") != orig:
        CH.write_text(orig, encoding="utf-8", newline="\n")
        print("   [强制还原原文件]")
finally:
    # 清理会话
    print("DONE")
