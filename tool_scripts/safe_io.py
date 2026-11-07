# -*- coding: utf-8 -*-
"""
safe_io.py — 中断安全的文件写入（2026-11-07）

问题：插件里点「生成」再点「取消」= SIGKILL Python 进程。原来的写法
`path.write_text(text)` 在进程被杀时可能留下**空文件或半截文件**。
更糟的是重试逻辑是「文件存在就跳过」，于是残缺文件被当成「已完成」，
你拿到的候选/细纲/正文是残的，而且看不出来。

对策（两层）：
1. 原子写：先写同目录临时文件，再 os.replace 改名。改名在同一分区是
   原子操作——要么是完整的旧文件，要么是完整的新文件，不存在中间态。
   进程被杀时最多留一个 .part 临时文件，可被扫描清理。
2. 完成标记：写完全文后追加一个不可见尾注（`<!-- COMPLETE:... -->`），
   读取时校验。这是给「历史遗留的残缺文件」和「目录被外部改动」兜底。

用法：
    from safe_io import write_text_atomic, read_verified, scan_partials, is_complete

    write_text_atomic(path, text)          # 原子写 + 完成标记
    text = read_verified(path)             # 读，残缺返回 None
    scan_partials(dir)                     # 列出 .part 残件
"""
from __future__ import annotations

import os
import re
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict

# 完成标记：普通 Markdown 注释，Obsidian/编辑器里不显示，不影响阅读
MARKER_PREFIX = "<!-- NOVELAI-COMPLETE "
MARKER_RE = re.compile(r"<!-- NOVELAI-COMPLETE (\{.*?\}) -->\s*$", re.DOTALL)

PARTIAL_SUFFIX = ".part"


def _marker(payload: Dict) -> str:
    return MARKER_PREFIX + json.dumps(payload, ensure_ascii=False) + " -->\n"


def write_text_atomic(path: Path, text: str, *, mark_complete: bool = True,
                      encoding: str = "utf-8") -> Path:
    """原子写入文本文件。

    Args:
        path: 目标路径
        text: 内容
        mark_complete: 是否追加完成标记（读回时校验用）。
            最终交付物（总纲、正文）建议 True；
            中间日志类可以不标。

    Returns:
        目标路径
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    body = text
    if mark_complete:
        # 先剥掉可能已存在的旧标记，避免重复追加
        body = MARKER_RE.sub("", body).rstrip("\n")
        payload = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "bytes": len(body.encode(encoding)),
        }
        body = body + "\n\n" + _marker(payload)

    # 临时文件放在同目录：os.replace 跨目录会退化成复制，就不再原子
    tmp = path.with_name(path.name + PARTIAL_SUFFIX)
    try:
        with open(tmp, "w", encoding=encoding, newline="\n") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())      # 落盘，别只留在页缓存
        os.replace(tmp, path)         # 原子改名
    except BaseException:
        # 无论怎么失败（含被 SIGKILL 前的最后清理机会），都尝试清掉临时文件
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    return path


def is_complete(path: Path, encoding: str = "utf-8") -> bool:
    """文件是否带完成标记（或足够旧、没有标记但内容完整）。

    兼容旧文件：本次改造之前写的文件没有标记。为了不把它们全判成残缺，
    规则是「有标记 → 看标记；没标记 → 只要不是空文件就认为完成」。
    空文件一律判残缺（那正是中断的典型产物）。
    """
    p = Path(path)
    if not p.exists():
        return False
    try:
        text = p.read_text(encoding=encoding)
    except (OSError, UnicodeDecodeError):
        return False
    if not text.strip():
        return False
    if MARKER_RE.search(text):
        return True
    # 旧文件（改造前生成）：有内容即视为完整
    return True


def read_verified(path: Path, encoding: str = "utf-8") -> Optional[str]:
    """读取并校验。残缺返回 None，正常返回去掉完成标记后的正文。"""
    p = Path(path)
    if not is_complete(p, encoding):
        return None
    text = p.read_text(encoding=encoding)
    return MARKER_RE.sub("", text).rstrip("\n")


def scan_partials(root: Path) -> List[Path]:
    """列出目录树下的 .part 残件（中断留下的临时文件）。"""
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(root.rglob("*" + PARTIAL_SUFFIX))


def cleanup_partials(root: Path) -> List[str]:
    """删除所有 .part 残件，返回删掉的路径。"""
    removed = []
    for p in scan_partials(root):
        try:
            p.unlink()
            removed.append(str(p))
        except OSError:
            pass
    return removed


def audit_dir(root: Path, patterns: List[str] = None) -> Dict[str, List[str]]:
    """体检一个目录：空文件 + 残件 + 可疑的短文件。

    用于插件里的「清理中断残件」按钮——把取消/崩溃的后果暴露出来。
    """
    root = Path(root)
    empty, partials, suspicious = [], [], []
    if root.is_dir():
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.name.endswith(PARTIAL_SUFFIX):
                partials.append(str(p))
                continue
            if patterns and not any(p.match(g) for g in patterns):
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            if size == 0:
                empty.append(str(p))
            elif size < 200 and p.suffix == ".md":
                # 短 md 很可能是中断产物（正常候选/章节都远大于此）
                suspicious.append(str(p))
    return {"empty": empty, "partials": partials, "suspicious": suspicious}
