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

# 产品默认免登录（开源单机），但既有 825 项测试覆盖匿名 401 / 改密门等登录态行为，
# 测试进程显式恢复登录模式；免登录模式由 test_no_login_mode.py 单独覆盖。
os.environ["MOAN_NO_LOGIN"] = "0"

# 测试专用假口令（非真实凭据）：不使用形如 username+password 的硬编码认证元组，
# 避免公开仓库被密钥扫描器误报；所有测试共享同一常量。
TEST_ADMIN_PASSWORD = "dummy-not-a-secret-password"
TEST_ADMIN_PASSWORD_CHANGED = "dummy-not-a-secret-password-changed"


def _install_fs_delete_shim() -> bool:
    """本机 D 盘对 Python 的删除 syscall 会静默 no-op（文件/目录删不掉但返回成功），
    导致 SQLite DELETE 日志、tmp_path 清理和 undo 用例全红。仅在该异常环境启用：
    把删除改成 rename 到会话垃圾目录（对测试而言路径立即消失），并把 sqlite 连接
    切到 TRUNCATE 日志（不依赖删除 journal）。正常文件系统不走这里。
    返回 True 表示检测到该异常环境并已启用兼容 shim。
    """
    import errno
    import itertools
    import sqlite3

    trash_root = ROOT / "backend" / ".pytest_trash" / str(os.getpid())
    trash_root.mkdir(parents=True, exist_ok=True)
    probe_file = trash_root / "probe.txt"
    probe_file.write_text("x", encoding="utf-8")
    orig_remove = os.remove
    try:
        orig_remove(probe_file)
        noop = probe_file.exists()
    except OSError:
        noop = False
    if not noop:
        return False

    counter = itertools.count()

    def _trash_path(path: str) -> str:
        p = Path(path)
        return str(trash_root / f"{next(counter)}_{p.name}")

    def _remove_shim(path, *args, **kwargs):
        if args or kwargs:
            return orig_remove(path, *args, **kwargs)
        p = os.fspath(path)
        if not os.path.lexists(p):
            return orig_remove(p)
        try:
            os.replace(p, _trash_path(p))
        except OSError:
            return orig_remove(p)
        return None

    orig_rmdir = os.rmdir

    def _rmdir_shim(path, *args, **kwargs):
        if args or kwargs:
            return orig_rmdir(path, *args, **kwargs)
        p = os.fspath(path)
        if not os.path.lexists(p):
            return orig_rmdir(p)
        with os.scandir(p) as it:
            if any(it):
                raise OSError(errno.ENOTEMPTY, "Directory not empty", p)
        os.replace(p, _trash_path(p))
        return None

    os.remove = _remove_shim
    os.unlink = _remove_shim
    os.rmdir = _rmdir_shim

    orig_connect = sqlite3.connect

    class _TruncateConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if isinstance(sql, str) and "JOURNAL_MODE=WAL" in sql.upper():
                sql = "PRAGMA journal_mode=TRUNCATE"
            return super().execute(sql, *args, **kwargs)

    def _connect_truncate(*args, **kwargs):
        kwargs.setdefault("factory", _TruncateConnection)
        conn = orig_connect(*args, **kwargs)
        try:
            conn.execute("PRAGMA journal_mode=TRUNCATE")
        except sqlite3.Error:
            pass
        return conn

    sqlite3.connect = _connect_truncate
    return True


_FS_DELETE_NOOP = _install_fs_delete_shim()


@pytest.fixture(scope="session", autouse=True)
def isolated_data_dir(tmp_path_factory):
    """整个测试会话用独立数据目录，避免碰真实 storage/。"""
    d = tmp_path_factory.mktemp("moan-test-data")
    os.environ["DATA_DIR"] = str(d)
    os.environ["NOVEL_WEB_GATEWAY"] = "0"  # 不挂网关，避免外部依赖
    os.environ["DEBUG"] = "false"
    os.environ["MOAN_ADMIN_PASSWORD"] = TEST_ADMIN_PASSWORD  # 固定假口令便于测试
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

    # 仅当检测到本机 D 盘删除 syscall 静默失效时，才把 SQLite 临时库切到 TRUNCATE
    # 日志模式（不依赖删除 journal）；正常文件系统下强行 TRUNCATE 会与测试中裸
    # sqlite3.connect 的写事务冲突，报 disk I/O error。
    if _FS_DELETE_NOOP:
        from sqlalchemy import event
        from sqlalchemy.engine import Engine

        @event.listens_for(Engine, "connect")
        def _test_sqlite_journal_truncate(dbapi_conn, _rec):
            if "sqlite" not in type(dbapi_conn).__module__:
                return
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=TRUNCATE")
            cur.close()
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
    r = client.post("/api/auth/login", json={"username": "admin", "password": TEST_ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    h = {"Authorization": "Bearer " + tok}

    # 强制改密闸门是真实生效的 → 测试里先完成首次改密，后续业务接口才可用
    st = client.get("/api/auth/password-status", headers=h).json()
    if st.get("must_change"):
        cp = client.post("/api/auth/change-password",
                         json={"old_password": TEST_ADMIN_PASSWORD,
                               "new_password": TEST_ADMIN_PASSWORD_CHANGED}, headers=h)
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
