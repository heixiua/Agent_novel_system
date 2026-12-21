"""阶段AR：豆包 CLI 通道封装单测（fake subprocess，不真调 doubao login）。"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace


class _FakeProc:
    """假 Popen：stdout 为行迭代器，poll 返回预设退出码（None=仍在跑）。"""

    def __init__(self, lines: list[str], rc: int | None = None):
        self.stdout = iter(lines)
        self._rc = rc
        self.killed = False

    def poll(self):
        return self._rc

    def kill(self):
        self.killed = True


def _fake_subprocess(*, run_fn=None, popen_fn=None, run_calls=None, popen_calls=None):
    """返回可替换 doubao_channel.subprocess 的命名空间。"""

    def _run(cmd, **kwargs):
        if run_calls is not None:
            run_calls.append((cmd, kwargs))
        if run_fn is None:
            raise AssertionError("测试未提供 run_fn")
        return run_fn(cmd, **kwargs)

    def _popen(cmd, **kwargs):
        if popen_calls is not None:
            popen_calls.append((cmd, kwargs))
        if popen_fn is None:
            raise AssertionError("测试未提供 popen_fn")
        return popen_fn(cmd, **kwargs)

    return SimpleNamespace(
        run=_run,
        Popen=_popen,
        TimeoutExpired=subprocess.TimeoutExpired,
        DEVNULL=subprocess.DEVNULL,
        PIPE=subprocess.PIPE,
        STDOUT=subprocess.STDOUT,
        CREATE_NO_WINDOW=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )


def _env(monkeypatch, tmp_path):
    cli = str(tmp_path / "doubao.cmd")
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DOUBAO_CLI_PATH", cli)
    monkeypatch.setenv("DOUBAO_SANDBOX_ROOT", str(sandbox))
    return cli, sandbox


# ---------------- start_login ----------------

def test_start_login_success_parses_qr_path(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    cli, _ = _env(monkeypatch, tmp_path)
    calls: list = []
    proc = _FakeProc([
        "正在获取登录二维码...\n",
        "QR_IMAGE=C:\\Temp\\doubao-qr\\qrcode.png\n",
        "请使用豆包移动端扫码并在手机上确认；按 Ctrl+C 可取消\n",
    ], rc=None)
    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(
        popen_fn=lambda cmd, **kw: proc, popen_calls=calls))

    res = dc.start_login(read_timeout=2)
    assert res["ok"] is True
    assert res["qr_path"] == "C:\\Temp\\doubao-qr\\qrcode.png"
    assert res["already_logged_in"] is False
    assert calls and calls[0][0][0] == cli
    assert calls[0][0][1:] == ["login", "--qr=png"]
    # 进程保持存活等待扫码
    assert dc._LOGIN["proc"] is proc and dc._LOGIN["qr_path"].endswith("qrcode.png")


def test_start_login_nonzero_exit_returns_error(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)
    proc = _FakeProc(["登录会话正被其他 CLI 进程使用。\n"], rc=1)
    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(popen_fn=lambda cmd, **kw: proc))

    res = dc.start_login(read_timeout=2)
    assert res["ok"] is False and res["qr_path"] == ""
    assert "退出码 1" in res["error"] and "登录会话" in res["error"]


def test_start_login_timeout_kills_process(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)
    proc = _FakeProc(["正在获取登录二维码...\n"], rc=None)
    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(popen_fn=lambda cmd, **kw: proc))

    res = dc.start_login(read_timeout=1)
    assert res["ok"] is False and "超时" in res["error"]
    assert proc.killed is True


def test_start_login_already_logged_in(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)
    proc = _FakeProc(["已登录，保留当前会话，不重复扫码。\n"], rc=0)
    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(popen_fn=lambda cmd, **kw: proc))

    res = dc.start_login(read_timeout=2)
    assert res["ok"] is True and res["qr_path"] == ""
    assert res["already_logged_in"] is True


def test_start_login_popen_oserror_returns_error(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)

    def boom(cmd, **kw):
        raise FileNotFoundError("no cli")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(popen_fn=boom))
    res = dc.start_login(read_timeout=2)
    assert res["ok"] is False and "无法启动豆包 CLI" in res["error"]


# ---------------- login_state ----------------

def test_login_state_logged_in(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    cli, _ = _env(monkeypatch, tmp_path)
    calls: list = []

    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=0, stdout="登录成功，账号已通过验证\n用户 ID：123\n", stderr="")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run, run_calls=calls))
    res = dc.login_state(timeout=5)
    assert res["logged_in"] is True
    assert "登录成功" in res["detail"]
    assert calls[0][0] == [cli, "auth", "status", "--verify"]
    assert calls[0][1]["capture_output"] is True and calls[0][1]["text"] is True
    assert calls[0][1]["timeout"] == 5


def test_login_state_not_logged_in_nonzero(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)

    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=2, stdout="", stderr="未找到通过验证的账号会话，请运行 `doubao login` 重新登录\n")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run))
    res = dc.login_state()
    assert res["logged_in"] is False
    assert "未找到通过验证的账号会话" in res["detail"]


def test_login_state_timeout(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _env(monkeypatch, tmp_path)

    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 1))

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run))
    res = dc.login_state(timeout=3)
    assert res["logged_in"] is False and "超时" in res["detail"]


# ---------------- run_prompt ----------------

def test_run_prompt_success(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    cli, sandbox = _env(monkeypatch, tmp_path)
    ws = sandbox / "book1"
    ws.mkdir()
    calls: list = []

    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=0, stdout="模型输出正文\n", stderr="")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run, run_calls=calls))
    res = dc.run_prompt(str(ws), "写一段话", timeout=15)
    assert res == {"ok": True, "text": "模型输出正文", "error": ""}
    cmd, kw = calls[0]
    assert cmd == [cli, "-C", str(ws.resolve()), "-p", "写一段话"]
    assert kw["capture_output"] is True and kw["text"] is True and kw["timeout"] == 15


def test_run_prompt_nonzero_exit(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _, sandbox = _env(monkeypatch, tmp_path)
    ws = sandbox / "book1"
    ws.mkdir()

    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout="", stderr="login_required: 请先登录\n")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run))
    res = dc.run_prompt(str(ws), "hi")
    assert res["ok"] is False and res["text"] == ""
    assert "退出码 1" in res["error"] and "login_required" in res["error"]


def test_run_prompt_timeout(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _, sandbox = _env(monkeypatch, tmp_path)
    ws = sandbox / "book1"
    ws.mkdir()

    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 1))

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run))
    res = dc.run_prompt(str(ws), "hi", timeout=4)
    assert res["ok"] is False and "超时" in res["error"]


def test_run_prompt_rejects_workspace_outside_sandbox(monkeypatch, tmp_path):
    from server.services import doubao_channel as dc

    _, sandbox = _env(monkeypatch, tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()

    def fake_run(cmd, **kw):
        raise AssertionError("越界路径不应触发子进程")

    monkeypatch.setattr(dc, "subprocess", _fake_subprocess(run_fn=fake_run))

    # 1) 绝对路径越界
    r1 = dc.run_prompt(str(outside), "hi")
    assert r1["ok"] is False and "越界" in r1["error"]
    # 2) 相对路径 ../ 穿越
    r2 = dc.run_prompt("../outside", "hi")
    assert r2["ok"] is False and "越界" in r2["error"]
    # 3) sandbox 内但目录不存在
    r3 = dc.run_prompt(str(sandbox / "nope"), "hi")
    assert r3["ok"] is False and "不存在" in r3["error"]
    # 4) 空 prompt
    r4 = dc.run_prompt(str(sandbox), "   ")
    assert r4["ok"] is False and "prompt" in r4["error"]


# ---------------- cli_path / qr_data_url ----------------

def test_cli_path_configurable(monkeypatch):
    from server.services import doubao_channel as dc

    monkeypatch.setenv("DOUBAO_CLI_PATH", r"D:\custom\doubao.cmd")
    assert dc.cli_path() == r"D:\custom\doubao.cmd"


def test_qr_data_url_reads_png_only(tmp_path):
    from server.services import doubao_channel as dc

    png = tmp_path / "qrcode.png"
    raw = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    png.write_bytes(raw)
    url = dc.qr_data_url(str(png))
    assert url.startswith("data:image/png;base64,")

    bad = tmp_path / "note.txt"
    bad.write_text("not png", encoding="utf-8")
    assert dc.qr_data_url(str(bad)) == ""
    assert dc.qr_data_url("") == ""
    assert dc.qr_data_url(str(tmp_path / "missing.png")) == ""


# ---------------- 路由：admin 权限下 doubao 分支不依赖网关挂载 ----------------

def test_route_doubao_login_and_state_bypass_gateway(client, auth, monkeypatch):
    from server.services import doubao_channel as dc

    monkeypatch.setattr(dc, "start_login", lambda: {
        "ok": True, "qr_path": "C:\\Temp\\qrcode.png",
        "detail": "等待手机扫码确认", "already_logged_in": False,
    })
    monkeypatch.setattr(dc, "qr_data_url", lambda p: "data:image/png;base64,AAAA")
    monkeypatch.setattr(dc, "login_state", lambda: {"logged_in": True, "detail": "登录成功，账号已通过验证"})

    r = client.post("/api/ai-channels-mine/accounts/login",
                    json={"account_id": "doubao", "channel": "doubao"}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["qr_path"].endswith("qrcode.png")
    assert body["qr_data_url"].startswith("data:image/png;base64,")

    s = client.get("/api/ai-channels-mine/accounts/login-state?account_id=doubao", headers=auth)
    assert s.status_code == 200, s.text
    sb = s.json()
    assert sb["ok"] is True and sb["logged_in"] is True and sb["state"] == "success"
    assert "登录成功" in sb["detail"]