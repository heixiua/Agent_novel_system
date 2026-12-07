"""S4（dist79 / 2026-12-07）：运行日志目录出口 log_dir() 三分支收口。

背景：旧代码把调用日志硬编码到项目根 `06_日志`，每次真实模型调用都会在
根目录重建该目录。S4 把日志出口收口到 engine/paths.py 的 log_dir()：
  1. MOAN_LOG_DIR 显式指定；
  2. 否则 DATA_DIR 设置 → DATA_DIR/logs；
  3. 否则 storage/logs。

规矩：lib.*/server.* 一律不在模块级 import；本文件只碰 engine.paths 与 engine 脚本。
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))

import paths  # noqa: E402


def test_log_dir_moan_log_dir_wins(monkeypatch, tmp_path):
    """分支 1：MOAN_LOG_DIR 优先于 DATA_DIR。"""
    custom = tmp_path / "custom-logs"
    monkeypatch.setenv("MOAN_LOG_DIR", str(custom))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    assert paths.log_dir() == custom
    assert custom.is_dir()


def test_log_dir_data_dir_branch(monkeypatch, tmp_path):
    """分支 2：DATA_DIR 设置时落到 DATA_DIR/logs。"""
    monkeypatch.delenv("MOAN_LOG_DIR", raising=False)
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    assert paths.log_dir() == data / "logs"
    assert (data / "logs").is_dir()


def test_log_dir_storage_fallback(monkeypatch, tmp_path):
    """分支 3：两者都未设置时回落到 storage/logs（PATHS.storage 替换为临时目录，不污染真库）。"""
    monkeypatch.delenv("MOAN_LOG_DIR", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)
    storage = tmp_path / "storage"
    monkeypatch.setattr(paths, "PATHS", dataclasses.replace(paths.PATHS, storage=storage))
    assert paths.log_dir() == storage / "logs"
    assert (storage / "logs").is_dir()


def test_api_client_log_uses_log_dir(monkeypatch, tmp_path):
    """api_client.LOG 必须落在 log_dir() 下，文件名 api_calls.jsonl。"""
    monkeypatch.delenv("MOAN_LOG_DIR", raising=False)
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    import importlib

    import api_client  # noqa: E402

    # 全量跑时 api_client 可能已被别的用例导入过，模块级 LOG 是导入期算的；
    # 这里必须 reload 一次，让 LOG 按当前 DATA_DIR 重算，否则断言依赖执行顺序。
    api_client = importlib.reload(api_client)

    assert api_client.LOG.name == "api_calls.jsonl"
    assert api_client.LOG.parent == paths.log_dir()


def test_active_write_points_no_root_log_dir():
    """回归护栏：活跃写入点与审计 prompt 内不得再出现根目录 06_日志 字样。"""
    engine = ROOT / "engine"
    for rel in (
        "api_client.py",
        "asset_inventory.py",
        "scheduler.py",
        "roles/prompts/auditor.md",
    ):
        text = (engine / rel).read_text(encoding="utf-8")
        assert "06_日志" not in text, f"{rel} 仍引用根目录 06_日志"
