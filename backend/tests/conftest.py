"""pytest 公共夹具：每个测试用**独立临时 data_dir + 独立 DB**，不碰用户真实书库。

豆包审查：之前 PASS 无法复现（测试脚本在 _e2e_tmp 且被删）。
这里落进 backend/tests，`pytest` 可直接跑。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "engine"))


@pytest.fixture(scope="session", autouse=True)
def isolated_data_dir(tmp_path_factory):
    """整个测试会话用独立数据目录，避免碰真实 storage/。"""
    d = tmp_path_factory.mktemp("moan-test-data")
    os.environ["DATA_DIR"] = str(d)
    os.environ["NOVEL_WEB_GATEWAY"] = "0"  # 不挂网关，避免外部依赖
    os.environ["DEBUG"] = "false"
    os.environ["MOAN_ADMIN_PASSWORD"] = "Test#Admin2026"  # 固定初始密码便于测试
    # 审查 P2（#5）：注册默认关闭。测试要造第二用户，这里显式打开；
    # 关闭行为本身由 test_security::test_register_closed_by_default 单独验证。
    from lib.config import settings

    # 硬闭环（2026-12-04 血案）：某个测试文件在模块级 `from lib.db import ...`
    # 会让 settings 在收集阶段就把 data_dir 固化到真实目录，全量跑时悄悄连上
    # 用户真实库（token fixture 直接 401「密码不正确」，55 个用例全 error）。
    # 这里断言 settings 真的指向本次临时目录，宁可整场测试红，也不许连真实库。
    assert str(settings.data_dir).startswith(str(d)), (
        f"settings.data_dir 已被提前固化到 {settings.data_dir}，不是本次临时目录 {d}。"
        f"检查是否有测试文件在模块级 import 了 lib.config / lib.db。"
    )

    settings.allow_register = True
    # 阶段AJ：C1 读感统稿默认开（settings.chapter_unify_enabled=True），旧用例的 fake pipeline 没有
    # 打桩统稿调用 → 测试会话统一关掉；专测统稿的用例用 monkeypatch 单独打开。
    settings.chapter_unify_enabled = False
    yield d


@pytest.fixture(scope="session")
def client(isolated_data_dir):
    from fastapi.testclient import TestClient

    from server.app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def token(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Test#Admin2026"})
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    h = {"Authorization": "Bearer " + tok}

    # 强制改密闸门是真实生效的 → 测试里先完成首次改密，后续业务接口才可用
    st = client.get("/api/auth/password-status", headers=h).json()
    if st.get("must_change"):
        cp = client.post("/api/auth/change-password",
                         json={"old_password": "Test#Admin2026",
                               "new_password": "Test#Admin2026x"}, headers=h)
        assert cp.status_code == 200, cp.text
        # 审查 P2（#4）：改密即吊销旧 token，这里直接用返回的新 token 继续
        tok = cp.json().get("access_token") or tok
    return tok


@pytest.fixture(scope="session")
def auth(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture()
def book(client, auth):
    """每测试一本干净的测试书。"""
    r = client.post("/api/books", json={"name": f"测试书-{os.urandom(4).hex()}", "genre": "test"},
                    headers=auth)
    assert r.status_code == 200, r.text
    b = r.json()
    bid = (b.get("book") or b).get("id") or b.get("id")
    yield {"id": bid, "resp": b}
    client.delete(f"/api/books/{bid}", headers=auth)
