"""架构契约测试（NIT-06）：把 import-linter / 目录铁律落成 pytest 断言。

只做源码静态扫描与文件存在性检查：
- 不 import backend/lib.* 或 backend/server.*（避免触发 settings.data_dir 固化到真实目录）；
- engine/paths.py 用 importlib 按文件路径单独加载（它只依赖标准库，无业务副作用）。
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
LIB_DIR = BACKEND_DIR / "lib"
PROMPTS_DIR = BACKEND_DIR / "server" / "prompting" / "prompts"
ENGINE_PATHS_FILE = REPO_ROOT / "engine" / "paths.py"


def _iter_lib_py_files() -> list[Path]:
    """列出 backend/lib 下全部 Python 源文件（跳过 __pycache__）。"""
    return sorted(
        p for p in LIB_DIR.rglob("*.py") if "__pycache__" not in p.parts
    )


def test_lib_does_not_depend_on_server() -> None:
    """地基规则：依赖方向单向，backend/lib 下源码不得 import server。

    用 AST 静态解析而非文本匹配，避免把注释/字符串里的 "from server" 误报。
    """
    violations: list[str] = []

    for path in _iter_lib_py_files():
        # utf-8-sig：仓库里存在仅带 BOM 的空 __init__.py，直接 utf-8 会喂给 ast 一个 U+FEFF
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name
                    if name == "server" or name.startswith("server."):
                        violations.append(f"{path.relative_to(BACKEND_DIR)}:{node.lineno}: import {name}")
            elif isinstance(node, ast.ImportFrom):
                # 绝对导入 server / server.xxx；相对导入（level>0）也在 lib 内部，不指向 server
                module = node.module or ""
                if node.level == 0 and (module == "server" or module.startswith("server.")):
                    violations.append(f"{path.relative_to(BACKEND_DIR)}:{node.lineno}: from {module} import ...")

    assert not violations, (
        "backend/lib 不得依赖 server（依赖必须单向），发现以下违规 import：\n"
        + "\n".join(violations)
    )


def test_prompt_templates_exist_and_nonempty() -> None:
    """prompt 真源必须存在且非空：防打包漏带 prompting/prompts/*.md（A7/P2 打包线踩过）。"""
    assert PROMPTS_DIR.is_dir(), f"prompt 真源目录不存在：{PROMPTS_DIR}"

    md_files = sorted(PROMPTS_DIR.glob("*.md"))
    assert md_files, f"prompt 真源目录下没有任何 *.md：{PROMPTS_DIR}"

    empty_or_whitespace = [
        p.name for p in md_files if not p.read_text(encoding="utf-8", errors="replace").strip()
    ]
    assert not empty_or_whitespace, (
        f"prompt 模板为空（或只有空白）：{empty_or_whitespace}"
    )


def test_engine_paths_module_exposes_paths_constant() -> None:
    """目录铁律：engine/paths.py 必须存在且 PATHS 常量可导入（路径唯一出口）。"""
    assert ENGINE_PATHS_FILE.is_file(), f"engine/paths.py 不存在：{ENGINE_PATHS_FILE}"

    # 按文件路径单独加载 engine/paths.py：只依赖标准库（os/dataclasses/pathlib），
    # 不把 engine 加入 sys.path，也不 import 任何 backend 业务模块。
    spec = importlib.util.spec_from_file_location("_contract_engine_paths", ENGINE_PATHS_FILE)
    assert spec is not None and spec.loader is not None, "无法为 engine/paths.py 构造 import spec"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)

    assert hasattr(module, "PATHS"), "engine/paths.py 缺少 PATHS 常量"
    paths = module.PATHS
    assert paths.root == REPO_ROOT.resolve(), (
        f"PATHS.root 应指向工作区根 {REPO_ROOT.resolve()}，实际 {paths.root}"
    )
    assert paths.engine == REPO_ROOT.resolve() / "engine"
    assert paths.config == REPO_ROOT.resolve() / "engine" / "config"


def test_contract_test_files_do_not_import_business_modules() -> None:
    """本测试模块自身不得在模块级 import lib/server 业务包（只允许标准库）。"""
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            forbidden.extend(a.name for a in node.names if a.name.split(".")[0] in {"lib", "server"})
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod.split(".")[0] in {"lib", "server"}:
                forbidden.append(mod)
    assert not forbidden, f"契约测试模块级不得 import 业务模块：{forbidden}"