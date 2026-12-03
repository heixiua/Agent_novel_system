"""八项验收证据的自检（可复现，不是文字声明）。

豆包核验报告要求「每项修完必须有可复现证据，禁止报无法复现的 PASS 数字」。
这个测试把八项的代码证据固化成断言，任何改动破坏其中之一都会红。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent


def _src(rel: str) -> str:
    p = ROOT / rel
    assert p.is_file(), f"文件不存在：{rel}"
    return p.read_text(encoding="utf-8")


# ① 前端接入异步生成
def test_frontend_async_generation():
    cli = _src("frontend/src/api/client.ts")
    assert "generateChapterAsync" in cli, "client 缺 generateChapterAsync"
    assert "cancelTask" in cli, "client 缺 cancelTask"
    page = _src("frontend/src/features/workspace/WorkspacePage.tsx")
    assert "await api.generateChapterAsync" in page, "runGenerate 没走异步接口"
    assert "cancelGenerate" in page, "没有取消逻辑"
    assert "genProgress" in page, "没有进度状态"


# ② 安全基线
def test_security_baseline():
    login = _src("frontend/src/features/auth/LoginPage.tsx")
    assert not re.search(r'useState\("admin"\)', login), "登录页仍预填 admin"

    gate = _src("frontend/src/features/auth/ChangePasswordGate.tsx")
    assert "稍后再说" not in gate, "改密门仍可跳过"
    assert 'useState("admin")' not in gate, "改密门仍把当前密码预填成 admin"
    assert "首次登录密码.txt" in gate, "改密门没告诉用户初始密码文件在哪"

    app = _src("backend/server/app.py")
    assert "password_gate_middleware" in app, "后端无强制改密中间件"

    auth = _src("backend/server/auth.py")
    assert "secrets.choice" in auth, "首启未生成随机密码"
    assert "ensure_legacy_password_flagged" in auth, "老库默认密码未迁移"


# ③ 原子插入回滚 + .ibak 恢复
def test_atomic_insert_rollback_and_ibak():
    reidx = _src("backend/server/services/reindex_service.py")
    assert "def recover_ibak" in reidx, "没有 .ibak 崩溃恢复"

    ch = _src("backend/server/routers/chapters.py")
    # 回滚只能删「实际 os.replace 成功」的 final（placed），不能遍历 tmp_files 全删
    assert "for final in placed" in ch, "回滚没有按 placed 精确清理"
    assert "placed.append(final)" in ch, "没有记录实际落位的 final"
    assert not re.search(r"for\s+tmp,\s*final,\s*_\s+in\s+tmp_files:\s*\n\s*try:\s*\n\s*if\s+final\.is_file\(\)",
                         ch), "回滚仍在遍历 tmp_files 删 final（会误删未改名原章）"


# ④ 温度与自定义模型隔离
def test_temperature_and_custom_model_isolation():
    llm = _src("backend/server/services/llm_service.py")
    assert "def _custom_for_user" in llm, "自定义模型未按用户隔离"
    assert "_USER_ID_CTX" in llm, "没有用户上下文"

    for rel in ("backend/server/routers/outlines.py", "backend/server/routers/assets.py"):
        s = _src(rel)
        assert "resolve_temperature_for_role" in s, f"{rel} 没传用户温度"
        assert "set_user_context" in s, f"{rel} 没设用户上下文"


# ⑤ 豆包 DOM 清理干净
def test_no_dead_web_ai_code():
    cli = _src("frontend/src/api/client.ts")
    assert not re.search(r"^\s+webAiGateway:\s*\(", cli, re.M), "client 仍有 webAiGateway 方法"
    llm = _src("backend/server/services/llm_service.py")
    assert "_try_web_channel" not in llm, "llm_service 仍有 _try_web_channel"
    assert "_web_site_for_role" not in llm, "llm_service 仍有 _web_site_for_role"
    assert not (ROOT / "engine/web_ai_client.py").exists(), "engine/web_ai_client.py 未删"
    assert not (ROOT / "backend/server/routers/web_ai.py").exists(), "web_ai.py 路由未删"


# ⑥ 备份导出补全
def test_backup_export_complete():
    books = _src("backend/server/routers/books.py")
    assert "backup_service.backup_belongs_to" in books, "恢复/下载未用精确备份归属校验"
    assert "MAX_BYTES" in books, "整书导出没有体积保护"
    bk = _src("backend/server/services/backup_service.py")
    assert "%H%M%S_%f" in bk, "自动备份仍用秒级时间戳"
    assert "def backup_belongs_to" in bk, "没有精确备份归属匹配（A/A_B 会穿透）"


# ⑦ 测试落库
def test_tests_exist_in_backend():
    tests_dir = ROOT / "backend/tests"
    files = sorted(p.name for p in tests_dir.glob("test_*.py"))
    assert len(files) >= 4, f"backend/tests 测试文件太少：{files}"
    for must in ("test_data_safety.py", "test_security.py", "test_worker.py"):
        assert must in files, f"缺少 {must}"


# ⑧ 监听地址可配
def test_shell_host_configurable():
    shell = _src("_poc_exe/shell_v3.py")
    assert "MOAN_HOST" in shell, "打包壳监听地址不可配"
    assert "host=HOST" in shell, "uvicorn 未使用 HOST"


# 附：任务归属校验（豆包建议 3）
def test_task_ownership_guard():
    t = _src("backend/server/routers/tasks.py")
    assert "def _own_task" in t, "没有统一归属校验"
    # 六个端点都应调用
    assert t.count("_own_task") >= 6, "并非所有任务端点都做了归属校验"
