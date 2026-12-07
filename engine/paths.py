"""路径集中定义（学到 Shotwise 的 lib/config 单一出口）。

**为什么有这个文件**：原来 5 个引擎脚本各自硬编码 "07_资料" 路径，
语料一搬就断。现在所有路径从这里取，改一处即可。

用法：
    from paths import PATHS, log_dir
    out = PATHS.corpus / "研究资料" / "蒸馏语料"
    logs = log_dir() / "api_calls.jsonl"
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# engine/ 的父目录 = 工作区根
ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Paths:
    """工作区所有标准路径的唯一来源。"""

    root: Path
    engine: Path
    corpus: Path          # 研究语料与资料（原 engine/07_资料，124MB）
    library: Path         # 书库真源（正式书稿）
    storage: Path         # 运行时数据（状态/日志/DB）
    docs: Path
    archive: Path
    config: Path          # 引擎配置真源（providers.json / books.json 等）

    @property
    def books_json(self) -> Path:
        """books.json（字数口径等）真源。"""
        return self.config / "books.json"

    @property
    def corpus_research(self) -> Path:
        """研究资料根（蒸馏语料/风格范式/考据卡等）。"""
        return self.corpus

    @property
    def distill_corpus(self) -> Path:
        """蒸馏语料（epub 抽出的 txt）。"""
        return self.corpus / "研究资料" / "蒸馏语料"

    @property
    def style_paradigms(self) -> Path:
        """风格范式目录。"""
        return self.corpus / "风格范式"


def _detect_corpus(root: Path) -> Path:
    """语料目录：优先 corpus/，兼容旧的 engine/07_资料（迁移期）。"""
    new = root / "corpus"
    if new.is_dir():
        return new
    legacy = root / "engine" / "07_资料"
    if legacy.is_dir():
        return legacy
    return new  # 都没有时返回新路径，调用方自行创建


PATHS = Paths(
    root=ROOT,
    engine=ROOT / "engine",
    corpus=_detect_corpus(ROOT),
    library=ROOT / "library",
    storage=ROOT / "storage",
    docs=ROOT / "docs",
    archive=ROOT / "_archive",
    config=ROOT / "engine" / "config",
)


def log_dir() -> Path:
    """运行日志目录的唯一出口（2026-12-07 S4：日志只落运行时数据目录，不写项目根）。

    优先级：
      1. 环境变量 `MOAN_LOG_DIR` 显式指定；
      2. 否则环境变量 `DATA_DIR` 已设置 → `DATA_DIR / "logs"`；
      3. 否则默认 `PATHS.storage / "logs"`。

    返回前自动 `mkdir(parents=True, exist_ok=True)`，调用方直接拼文件名即可。
    """
    explicit = os.environ.get("MOAN_LOG_DIR", "").strip()
    if explicit:
        out = Path(explicit)
    else:
        data_dir = os.environ.get("DATA_DIR", "").strip()
        out = Path(data_dir) / "logs" if data_dir else PATHS.storage / "logs"
    out.mkdir(parents=True, exist_ok=True)
    return out
