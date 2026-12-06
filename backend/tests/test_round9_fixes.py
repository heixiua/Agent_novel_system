"""第九轮定向回归：撤销伏笔源文件后的索引级联（P1）+ P2-1/2/4。

测试模块只允许在函数/fixture 内 import lib.*/server.*，避免 pytest 收集阶段
把 settings.data_dir 固化到真实库（见 AGENTS.md 的已知坑）。
"""
from __future__ import annotations

import json
from pathlib import Path


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p: Path, s: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8", newline="\n")


def _assets(client, auth, bid: str) -> tuple[list[dict], dict]:
    r = client.get(f"/api/books/{bid}/assets", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("assets") or [], d.get("counts") or {}


def _proposal_text(target: str, content: str) -> str:
    p = {"op": "write_asset", "target": target, "content": content, "reason": "第九轮回归"}
    return "确认一下。\n\n<<PROPOSE>>\n" + json.dumps(p, ensure_ascii=False) + "\n<<END>>"


def test_r9_p1_undo_fubi_marks_derived_stale_and_clears_assets(client, auth, book, monkeypatch):
    """P1：撤销新建的伏笔.md 后，不能回退 foreshadow.json 长回幽灵卡。"""
    from server.services import llm_service as L

    bid = book["id"]
    root = _content_root(client, auth, bid)
    target = root / "canon" / "伏笔.md"
    body = "# 伏笔\n\n" + "".join(
        f"- F{i}：测试伏笔{i}｜埋设：第1章；回收：卷2。\n" for i in range(1, 9)
    )

    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": _proposal_text("canon/伏笔.md", body), "model": "stub",
    })
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "R9 P1"},
                      headers=auth).json()["session_id"]
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "写伏笔"}, headers=auth)
    assert r.status_code == 200, r.text
    mid = r.json()["message"]["id"]
    c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
    assert c.status_code == 200, c.text
    rid = c.json()["revert_id"]

    # 确认写入后应是 8 张 suspense（来自伏笔.md，不是 json）
    rows, counts = _assets(client, auth, bid)
    assert counts.get("suspense") == 8, counts
    assert all(x["rel_path"] == "canon/伏笔.md" for x in rows if x["kind"] == "suspense")

    # 先跑一次档案构建，真实复现 R8：foreshadow.json 已存在，撤销时才会留下旧快照
    rb0 = client.post(f"/api/books/{bid}/archive/rebuild", headers=auth)
    assert rb0.status_code == 200, rb0.text
    assert (root / "canon" / "foreshadow.json").is_file(), "档案构建应生成派生快照"

    # 撤销：文件删除、派生 json 标 stale、assets 归零、章节档案不再显示伏笔
    u = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
    assert u.status_code == 200, u.text
    assert u.json()["action"] == "deleted"
    assert not target.exists()
    derived = root / "canon" / "foreshadow.json"
    assert derived.is_file(), "派生快照应保留但标 stale，便于审计"
    dj = json.loads(derived.read_text(encoding="utf-8"))
    assert dj.get("stale") is True
    assert dj.get("stale_source") == "canon/伏笔.md"

    rows2, counts2 = _assets(client, auth, bid)
    assert counts2.get("suspense", 0) == 0, [x for x in rows2 if x["kind"] == "suspense"]
    ch = client.get(f"/api/books/{bid}/archive/chapter/1", headers=auth)
    assert ch.status_code == 200, ch.text
    tags = [s["tag"] for s in ch.json().get("sections") or []]
    assert "伏笔" not in tags, tags

    # 重复 sync 仍是 0；重建档案写空 foreshadow.json，也不产生幽灵卡
    s2 = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert s2.status_code == 200, s2.text
    assert _assets(client, auth, bid)[1].get("suspense", 0) == 0
    rb = client.post(f"/api/books/{bid}/archive/rebuild", headers=auth)
    assert rb.status_code == 200, rb.text
    assert rb.json().get("foreshadows") == 0, rb.text
    assert json.loads(derived.read_text(encoding="utf-8")).get("items") == []
    assert _assets(client, auth, bid)[1].get("suspense", 0) == 0

    # 再写同一路径：恢复 8 张，重复 sync 不重复
    _write(target, body)
    for _ in range(2):
        sr = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
        assert sr.status_code == 200, sr.text
    rows3, counts3 = _assets(client, auth, bid)
    assert counts3.get("suspense") == 8, counts3
    names = [x["name"] for x in rows3 if x["kind"] == "suspense"]
    assert len(names) == len(set(names)) == 8, names


def test_r9_p1_undo_setting_and_character_removes_their_cards(client, auth, book, monkeypatch):
    """同类回填防护：撤销新建的设定/角色 md，也不能留下指向已删文件的卡。"""
    from server.services import llm_service as L

    bid = book["id"]
    root = _content_root(client, auth, bid)
    cases = [
        ("canon/设定.md", "# 设定\n\n## 世界观\n测试。\n", "setting"),
        ("canon/角色.md", "# 角色\n\n## 阿岚\n27 岁。\n", "character"),
    ]
    for rel, body, kind in cases:
        target = root / rel
        monkeypatch.setattr(L, "_chat", lambda *a, **k: {
            "ok": True, "text": _proposal_text(rel, body), "model": "stub",
        })
        sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": f"R9 {kind}"},
                          headers=auth).json()["session_id"]
        r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                        json={"content": "写材料"}, headers=auth)
        mid = r.json()["message"]["id"]
        c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
        assert c.status_code == 200, c.text
        rid = c.json()["revert_id"]
        _, counts = _assets(client, auth, bid)
        assert counts.get(kind, 0) > 0, (kind, counts)

        u = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
        assert u.status_code == 200, u.text
        assert not target.exists(), rel
        rows, counts2 = _assets(client, auth, bid)
        assert counts2.get(kind, 0) == 0, (kind, counts2)
        for row in rows:
            assert (root / row["rel_path"]).is_file(), (row["name"], row["rel_path"])


def test_r9_p2_1_qc_strips_self_talk_but_keeps_p1(monkeypatch):
    from server.services import llm_service as L

    raw = json.dumps({
        "pass": False,
        "issues": [{
            "level": "P1",
            "type": "场景拍",
            "quote": "凌晨四点的钟声没有响",
            "why": "让我们重新审视 P1：结尾未执行“凌晨四点”时间节点收束。",
            "fix": "实际上，补一句凌晨四点更鼓或钟声，让第6拍闭环。",
        }],
        "scene_beats_covered": 5,
        "summary": "让我们重新审视全章：实际上结尾没有收束。",
    }, ensure_ascii=False)
    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": raw, "model": "stub", "degraded": False,
    })

    r = L.check_chapter({}, "草稿正文")
    assert r["ok"] is True
    assert r["p1_count"] == 1, "清洗不能丢掉 P1 计数"
    why = r["issues"][0]["why"]
    summary = r["summary"]
    assert "结尾未执行" in why and "时间节点收束" in why
    assert "补一句凌晨四点" in r["issues"][0]["fix"]
    assert "结尾没有收束" in summary
    for text in (why, summary, r["issues"][0]["fix"]):
        for marker in ("让我", "我们重新", "实际上", "等等"):
            assert marker not in text, (marker, text)


def test_r9_p2_2_shared_cards_open_at_their_section(client, auth, book):
    """P2-2：设定/角色/悬念卡默认定位到自己的 ## 段或 F 行。"""
    bid = book["id"]
    root = _content_root(client, auth, bid)
    _write(root / "canon" / "设定.md", """# 设定

## 题材定位
都市悬疑。

## 世界观
档案馆的夜班有一套不写在纸上的规矩。
""")
    _write(root / "canon" / "角色.md", """# 角色

## 沈知微
34 岁，夜班档案员。

## 阿岚
27 岁，渡口调度员。
""")
    _write(root / "canon" / "伏笔.md", """# 伏笔

- F1：第一条第1章埋。
- F3：第三条｜埋设：第2章；回收：卷2。
- F8：第八条｜埋设：第3章；回收：卷2。
""")
    sr = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert sr.status_code == 200, sr.text
    rows, _ = _assets(client, auth, bid)
    by_name = {x["name"]: x for x in rows}

    cases = [
        ("设定：世界观", "## 世界观", "## 题材定位"),
        ("角色：阿岚", "## 阿岚", "## 沈知微"),
        ("伏笔：F3", "- F3", "- F1"),
    ]
    for name, starts, earlier in cases:
        a = by_name[name]
        r = client.get(f"/api/books/{bid}/assets/{a['id']}", headers=auth)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["text"].startswith(starts), (name, d["text"][:80])
        assert earlier not in d["text"], (name, d["text"][:120])
        assert earlier in d["full_text"], (name, "full_text 应保留全文")
        assert d["focus"], name


def test_r9_p2_4_archive_summary_has_two_sentences_and_clean_cast(tmp_path):
    from server.services.archive_build_service import build_archive
    from server.services.archive_service import build_chapter_archive

    _write(tmp_path / "canon" / "角色.md", """# 角色

## 沈知微
34 岁，市档案馆夜班档案员，前海事记者。身份：因调查旧案被报社辞退后转档系统。性格：冷、慢、不轻易表态。
""")
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n市档案馆。\n")
    _write(tmp_path / "chapters" / "第03章.md", """上午十点，市档案馆接待室。

远舟集团的人来了。

沈知微站在落地窗前，看着对面坐下的一位中年男人。他穿着深灰色西装。
""")
    build_archive(tmp_path)
    ch = build_chapter_archive(tmp_path, 3)
    texts = {s["tag"]: s["text"] for s in ch["sections"]}
    summary = texts["梗概"]
    assert summary.count("。") >= 2, summary
    assert "远舟集团的人来了" in summary, summary
    assert summary.endswith("。"), summary
    cast = (tmp_path / "canon" / "chapter_cast_第03章.md").read_text(encoding="utf-8")
    assert "性格：冷" not in cast, cast
    assert "实习" not in cast, cast
    assert "34 岁，市档案馆夜班档案员，前海事记者。" in cast, cast
