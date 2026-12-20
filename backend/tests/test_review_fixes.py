"""2026-12-03 外部审查（dist43）问题回归测试。

覆盖 P1/P2 里能在接口层验证的部分：
- #1 采纳 405（相对路径传参）
- #18 采纳后 md5 同步
- #7 双窗口并发保存 409
- #6 删除进回收站 + 恢复
- #17 空指令生成在入队前拦下
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _mk_draft(book_root: str, number: int, text: str) -> str:
    d = Path(book_root) / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    name = f"ch{number:02d}_20261203_120000.json"
    (d / name).write_text(
        json.dumps({"chapter": number, "text": text, "model": "test",
                    "check": {"pass": True, "p1_count": 0, "p2_count": 0}},
                   ensure_ascii=False),
        encoding="utf-8", newline="\n",
    )
    return name


def _book_root(client, auth, bid: str) -> str:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["book"]["content_root"]


def test_adopt_accepts_relative_path_and_updates_md5(client, auth, book):
    """审查 P1 #1/#18：前端曾传 'drafts/xx.json' → 405；采纳后 md5 要同步。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    text = "雨夜的便利店，灯光白得发冷。他把伞收起来，抖落一地水。"
    name = _mk_draft(root, 1, text)

    # 1) 纯文件名（前端修复后的传参方式）
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["adopted_to"].endswith(".md")

    # 2) 整段相对路径（旧前端写法；后端 :path + basename 必须兜住，不能再 405）
    text2 = "第二章的内容，用来验证相对路径也能采纳。"
    name2 = _mk_draft(root, 2, text2)
    r2 = client.post(f"/api/books/{bid}/drafts/drafts/{name2}/adopt", headers=auth)
    assert r2.status_code == 200, r2.text
    assert text2 in client.get(f"/api/books/{bid}/chapters/2", headers=auth).json()["text"]

    # 磁盘内容
    ch = client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()
    assert text in ch["text"]

    # md5 已同步（不再需要重启对账）
    import hashlib

    expect = hashlib.md5(text.encode("utf-8")).hexdigest()
    assert ch["chapter"]["md5"] == expect, "采纳后 md5 未更新"


def test_concurrent_save_conflict_returns_409(client, auth, book):
    """审查 P2 #7：带旧 md5 保存要 409，不能静默覆盖。"""
    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters", json={"number": 3, "title": "第三章", "text": "初始"},
                headers=auth)
    cur = client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()
    base_md5 = cur["chapter"]["md5"]
    assert base_md5

    # A 先保存（模拟另一窗口写入）
    r1 = client.patch(f"/api/books/{bid}/chapters/3", json={"text": "A先写的内容"}, headers=auth)
    assert r1.status_code == 200

    # B 拿着旧 md5 保存 → 409
    r2 = client.patch(f"/api/books/{bid}/chapters/3",
                      json={"text": "B后写的内容", "base_md5": base_md5}, headers=auth)
    assert r2.status_code == 409, r2.text
    # A 的内容没被覆盖
    assert "A先写" in client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()["text"]

    # 带最新 md5 再存 → 成功
    newest = client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()["chapter"]["md5"]
    r3 = client.patch(f"/api/books/{bid}/chapters/3",
                      json={"text": "B基于最新版写入", "base_md5": newest}, headers=auth)
    assert r3.status_code == 200


def test_delete_goes_to_trash_and_can_restore(client, auth):
    """审查 P2 #6：删除后有回收站入口，能恢复且章节回来。"""
    r = client.post("/api/books", json={"name": f"回收站测试-{os.urandom(3).hex()}", "genre": "t"},
                    headers=auth)
    bid = r.json()["book"]["id"]
    slug = r.json()["book"]["slug"]
    client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "一", "text": "内容"},
                headers=auth)

    assert client.delete(f"/api/books/{bid}", headers=auth).status_code == 200
    tr = client.get("/api/books/trash", headers=auth).json()
    hit = [x for x in tr["items"] if x["slug"] == slug]
    assert hit, f"回收站里找不到 {slug}"
    assert hit[0]["name"].startswith("回收站测试")

    rr = client.post(f"/api/books/trash/{slug}/restore", headers=auth)
    assert rr.status_code == 200, rr.text
    new_id = rr.json()["book"]["id"]
    chs = client.get(f"/api/books/{new_id}/chapters", headers=auth).json()["chapters"]
    assert len(chs) == 1 and "内容" in client.get(
        f"/api/books/{new_id}/chapters/1", headers=auth).json()["text"]


def test_empty_instruction_generate_blocked_before_task(client, auth, book):
    """审查 P3 #17：空指令 + 无上下文 → 400，不留下失败任务。"""
    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters", json={"number": 9, "title": "空", "text": ""}, headers=auth)
    before = len(client.get("/api/tasks?limit=200", headers=auth).json()["tasks"])
    r = client.post(f"/api/books/{bid}/chapters/9/generate-async",
                    json={"instruction": "   ", "check": False}, headers=auth)
    assert r.status_code == 400, r.text
    assert "没有可写的输入" in r.json()["detail"]
    after = len(client.get("/api/tasks?limit=200", headers=auth).json()["tasks"])
    assert after == before, "空指令不应留下任务记录"
