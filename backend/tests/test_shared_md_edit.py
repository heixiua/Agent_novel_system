"""共享 canon md 的段/行级编辑回归。

共享文件一文件装多条；保存必须只替换当前 ## 段 / F 行，不能覆写整份。
注意：测试模块只许在函数内 import lib.* / server.*，避免 pytest 收集阶段
把 settings.data_dir 固化到真实目录（conftest 会整场红）。
"""
from __future__ import annotations


def _assets_module():
    from server.routers import assets

    return assets


def test_setting_section_edit_preserves_other_sections():
    m = _assets_module()
    original = """# 设定

## 力量体系

五阶授纹。

## 规则与代价

- 一星复评：败则以命填账。
- 裂匾冻结：七日内不得换匾。

## 地理与交通

- 复评街。
"""
    new = m._replace_shared_md(
        original,
        "canon/设定.md",
        "设定：规则与代价",
        "## 规则与代价\n\n- 一星复评：败则罚流水三成。\n- 新增边界：复评须当众。",
    )
    assert "## 力量体系" in new
    assert "五阶授纹。" in new
    assert "## 地理与交通" in new
    assert "一星复评：败则以命填账。" not in new
    assert "一星复评：败则罚流水三成。" in new
    assert new.count("## 规则与代价") == 1


def test_foreshadow_line_edit_preserves_other_lines():
    m = _assets_module()
    original = """# 伏笔

- F001｜金匾裂口｜类型：single_beat｜埋设：第1章｜状态：待回收
- F002｜第三炉｜类型：identity_secret｜埋设：第1章｜状态：待回收
- F003｜焦丹渣｜类型：through_object｜埋设：第1章｜状态：待回收
"""
    new = m._replace_shared_md(
        original,
        "canon/伏笔.md",
        "伏笔：F002",
        "- F002｜第三炉仍在运转｜类型：identity_secret｜埋设：第2章｜状态：待回收",
    )
    assert "- F002｜第三炉仍在运转" in new
    assert "- F001｜金匾裂口" in new
    assert "- F003｜焦丹渣" in new
    assert "第三炉｜类型" not in new


def test_foreshadow_edit_rejects_adding_or_renumbering():
    import pytest
    from fastapi import HTTPException

    m = _assets_module()
    original = "# 伏笔\n\n- F001｜旧条目\n- F002｜另一条\n"
    with pytest.raises(HTTPException):
        m._replace_shared_md(
            original,
            "canon/伏笔.md",
            "伏笔：F001",
            "- F001｜新条目\n- F009｜偷偷新增",
        )
    with pytest.raises(HTTPException):
        m._replace_shared_md(original, "canon/伏笔.md", "伏笔：F001", "- F002｜改号")


def test_shared_summary_is_short_content_not_full_line():
    m = _assets_module()
    excerpt = "- F001｜金匾裂口边缘有二次修补痕迹，暗示金匾本身来历有问题｜类型：single_beat｜埋设：第1章"
    s = m._shared_md_display_summary(excerpt, "canon/伏笔.md")
    assert not s.startswith("- F001")
    assert "金匾裂口" in s
    assert len(s) <= 80


def _content_root(client, auth, bid):
    from pathlib import Path

    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p, s):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8", newline="\n")


def test_shared_asset_patch_api_only_replaces_current_section(client, auth, book):
    """端到端：共享 md 卡 read=可编辑，PATCH=只替换当前段，其他段保留。"""
    bid = book["id"]
    root = _content_root(client, auth, bid)
    _write(root / "canon" / "设定.md", """# 设定

## 力量体系

五阶授纹。

## 规则与代价

- 一星复评：败则以命填账。
- 裂匾冻结：七日内不得换匾。

## 地理与交通

- 复评街。
""")
    sr = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert sr.status_code == 200, sr.text
    assets = client.get(f"/api/books/{bid}/assets", headers=auth).json()["assets"]
    target = next(a for a in assets if a["name"] == "设定：规则与代价")

    rd = client.get(f"/api/books/{bid}/assets/{target['id']}", headers=auth)
    assert rd.status_code == 200, rd.text
    d = rd.json()
    assert d["readonly"] is False
    assert d["show_full_text"] is True
    assert "一星复评" in d["text"]
    assert not d["text"].startswith("## 规则与代价"), "编辑器只拿正文，不拿结构标题"

    new_body = "- 一星复评：败则罚流水三成。"
    pr = client.patch(
        f"/api/books/{bid}/assets/{target['id']}",
        headers=auth,
        json={"text": new_body},
    )
    assert pr.status_code == 200, pr.text

    full = (root / "canon" / "设定.md").read_text(encoding="utf-8")
    assert "## 力量体系" in full
    assert "五阶授纹。" in full
    assert "## 地理与交通" in full
    assert "一星复评：败则以命填账。" not in full
    assert "一星复评：败则罚流水三成。" in full
    # 保存后读回：当前卡是短摘要，不能比详述长
    rd2 = client.get(f"/api/books/{bid}/assets/{target['id']}", headers=auth).json()
    assert "罚流水三成" in rd2["text"]
    assert len(rd2["asset"]["summary"]) <= 80
