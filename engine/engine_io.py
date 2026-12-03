#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""engine_io.py —— 把历史上反复踩的坑封死在底层（原子写/备份/真实返回码/复述检测）。

由来：Agent novel 225 commits 里反复修的 8 类坑——
  双源不同步、闸门静默吞码、覆盖不备份、路径硬编码、中文乱码、只查不落地、复述循环、归档时序。
所有写文件/跑子进程/判失败的地方，一律走这里，不许各处自己 write_text / 信 stdout 的 exit 字段。
"""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ── 1. 原子写（防 SIGKILL 半截文件 / 残件被"存在即跳过"永久吞掉） ──
def atomic_write(path: Path, content: str, *, backup: bool = False,
                 bak_dir: Path | None = None) -> Path | None:
    """写文件：.part 临时文件 → flush+fsync → os.replace 原子替换。
    backup=True 时先把旧文件复制到 bak_dir（默认 98_归档/覆盖前/）。
    返回备份路径（没备份则 None）。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = None
    if backup and path.is_file():
        bd = bak_dir or (path.parents[2] / "98_归档" / "覆盖前")
        bd.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        bak = bd / f"{path.stem}_{ts}{path.suffix}"
        shutil.copy2(path, bak)
    tmp = path.with_name(path.name + ".part")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return bak


# ── 2. 真实返回码（不许信 stdout 里的 exit 字段） ──
def run(argv: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess:
    """跑子进程，强制 UTF-8（防 GBK 把中文写成 U+FFFD），返回真实 CompletedProcess。"""
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(argv, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env, timeout=timeout)


def run_json(argv: list[str], *, timeout: int = 180) -> tuple[dict | None, int, str]:
    """跑输出 JSON 的检查器 → (解析结果 or None, 真实returncode, stderr/失败原因)。
    调用方必须用真实 returncode 判断是否失败，不许只看 JSON 里的 exit。
    """
    cp = run(argv, timeout=timeout)
    if cp.returncode != 0 and not (cp.stdout or "").strip().startswith("{"):
        return None, cp.returncode, (cp.stderr or cp.stdout or "无输出")[:300]
    m = re.search(r"\{[\s\S]*\}", cp.stdout or "")
    if not m:
        return None, cp.returncode, "输出无 JSON"
    try:
        return json.loads(m.group(0)), cp.returncode, ""
    except Exception as e:
        return None, cp.returncode, f"JSON解析失败: {e}"


# ── 3. 复述检测（防"给上下文→模型把原文复述一遍"老坑） ──
def is_parrot(new_text: str, source_text: str, *, window: int = 60) -> bool:
    """新文本开头与源文本任一段大段重合 = 复述，判失败。"""
    ns = re.sub(r"\s+", "", new_text)[:window]
    src = re.sub(r"\s+", "", source_text)
    if len(ns) < 15:  # 太短判不了，放过（避免误伤）
        return False
    probe = ns[:min(len(ns), 30)]  # 用前30字（短文本用全部）做探针
    return probe in src


# ── 4. 结构化 patch 解析与应用（D 方案核心） ──
PATCH_RE = re.compile(r"<<<PATCH>>>([\s\S]*?)<<<END>>>")


def parse_patch(text: str) -> list[dict]:
    """从 reviser 输出里抽 <<<PATCH>>> [...] <<<END>>> 块，返回 patch 列表。
    patch 项: {"find": "原文片段", "replace": "替换文本", "reason": "为什么"}。
    找不到 patch 块返回空列表（调用方据此判失败，不许拿带说明的输出当正文落盘）。
    """
    blocks = PATCH_RE.findall(text)
    if not blocks:
        return []
    out = []
    for b in blocks:
        try:
            data = json.loads(b.strip())
        except Exception:
            continue
        items = data if isinstance(data, list) else data.get("patches", [])
        for it in items:
            if isinstance(it, dict) and it.get("find") and "replace" in it:
                out.append({"find": it["find"], "replace": it["replace"],
                            "reason": it.get("reason", "")})
    return out


def _norm_find(s: str) -> str:
    """find 匹配前归一化：引号统一、空白折叠（模型常把""写成『』或改换行）。"""
    s = s.replace("『", "“").replace("』", "”")
    s = s.replace("「", "“").replace("」", "”")
    s = re.sub(r"\s+", "", s)
    return s


def apply_patch(text: str, patches: list[dict], *, strict: bool = True) -> tuple[str, list[str]]:
    """把 patch 应用到文本。strict=True 时任一 find 找不到就整批失败（不静默跳过）。
    find 匹配做引号/空白归一化容错；找不到时再试"前30字前缀定位"。
    返回 (新文本, 失败原因列表)。
    """
    fails = []
    result = text
    for p in patches:
        find, repl = p["find"], p["replace"]
        if find in result:
            result = result.replace(find, repl, 1)
            continue
        # 容错1：归一化后定位（在原文里逐字符滑窗找归一化相等的位置）
        nf = _norm_find(find)
        hit = None
        if nf:
            # 在 result 上按"归一化后包含"找；用原字符长度回溯原文片段
            nr = _norm_find(result)
            idx = nr.find(nf)
            if idx >= 0:
                # 粗略回溯：从 result 头扫，累积非空白字符到 idx 个为止
                cnt, a = 0, 0
                for i, ch in enumerate(result):
                    if not ch.isspace():
                        cnt += 1
                        if cnt >= idx + len(nf):
                            a = i + 1
                            break
                hit = result[:a][-len(find):] if len(find) <= a else result[:a]
                # 更稳：直接取归一化区间对应的原文——用逐字对齐
                hit = _slice_by_norm(result, idx, len(nf))
        if hit and hit in result:
            result = result.replace(hit, repl, 1)
            continue
        fails.append(f"找不到片段: {find[:40]}")
    return (result, fails) if not fails else (text, fails)


def _slice_by_norm(text: str, start: int, length: int) -> str:
    """在 text 中取"归一化后 [start, start+length)" 对应的原文子串。"""
    cnt = 0; a = None; b = None
    for i, ch in enumerate(text):
        if ch.isspace():
            continue
        if a is None and cnt == start:
            a = i
        cnt += 1
        if a is not None and cnt == start + length:
            b = i + 1
            break
    if a is None:
        return ""
    if b is None:
        b = len(text)
    return text[a:b]


# ── 5b. 剥离模型输出里的"规划元信息"（戏核三行/修改说明/任务卡前言） ──
def strip_preamble(text: str) -> tuple[str, int]:
    """模型常把'戏核三行/修改说明/以下是正文'等规划文字连同正文一起吐出。
    落盘前剥掉，只留正文。返回(正文, 剥离的字符数)。保守：宁可少剥，不误删正文。
    """
    lines = text.splitlines()
    start = 0
    # 常见的元信息起始标记：
    #   **戏核三行** / 戏核三行： / **修改说明** / 修改后的完整正文 / 以下是正文 / ```markdown
    meta_head = re.compile(
        r"^\s*(?:\*\*)?(?:戏核三行|修改说明|修改思路|以下是正文|下面是正文|"
        r"修改后的完整正文|任务卡|写作思路|创作思路)(?:\*\*)?\s*[:：]?", re.I)
    # 正文分隔线：*** / --- / ===== / 修改后的完整正文
    sep = re.compile(r"^\s*(?:\*{3,}|-{3,}|={3,})\s*$")
    i = 0
    in_meta = False
    while i < len(lines):
        ln = lines[i]
        if meta_head.match(ln):
            in_meta = True
        if in_meta and sep.match(ln):
            # 分隔线之后是正文
            start = i + 1
            break
        i += 1
    # 兜底：若有 ```markdown ... ``` 代码块包裹，取代码块内容
    if start == 0 and "```" in text:
        m = re.search(r"```(?:markdown|md)?\s*\n([\s\S]*?)\n```", text)
        if m:
            body = m.group(1).strip()
            return body, len(text) - len(body)
    if start > 0:
        body = "\n".join(lines[start:]).strip()
        return body, len(text) - len(body)
    # 数字编号列表开头（1. **...** 2. **...**）+ 结尾"正文：" 也剥
    m = re.search(r"(?:修改后的完整正文|正文如下|正文：|正文:)\s*\n([\s\S]+)", text)
    if m:
        body = m.group(1).strip()
        return body, len(text) - len(body)
    return text.strip(), 0


# ── 5c. 清除正文里的 Markdown 强调标记（模型爱用 **/ * 表示内心戏，但正文不许有） ──
def clean_md_emphasis(text: str) -> tuple[str, int]:
    """去掉正文中的 ** 加粗 与 * 斜体 标记（保留文字本身）。
    只处理成对标记，** 先于 *。返回(清理后, 去除的标记字符数)。
    """
    before = len(text)
    text = text.replace("**", "")  # 加粗标记
    # 单星号包裹：只在成对出现时去掉（用正则，避免误删乘号）
    text = re.sub(r"(?<!\*)\*(?!\*)([^*\n]{1,120}?)(?<!\*)\*(?!\*)", r"\1", text)
    # 兜底：残留的孤立星号（模型漏配对的）直接删
    text = text.replace("*", "")
    return text, before - len(text)


# ── 5. 缓存前缀指纹（C 方案：确认前缀字节稳定，变了就缓存失效需重算） ──
import hashlib  # noqa: E402


def prefix_hash(messages: list[dict]) -> str:
    """对 system + 第一条 user 的"上下文部分"做指纹，供缓存/降级校验字节稳定。"""
    blob = ""
    for m in messages[:2]:
        blob += m.get("role", "") + "\n" + m.get("content", "") + "\n"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def md5_12(path: Path) -> str:
    """文件指纹的唯一口径：md5 大写、取前 12 位。

    2026-11-26 实账：`hexdigest().upper()[:12]` 这个一行式在 12 个文件里各写一遍（14 处）。
    手写本身还没出事，出事的会是**位宽写错**——有人写 [:10] 或 [:16]，
    台账/派单/回执的指纹就对不上，而且是静默对不上。所以这里给出唯一实现，
    selfcheck 另挂「md5 位宽哨兵」：谁写出非 12 位的切片就报异常。
    新代码请用本函数；存量 14 处暂不改（改一遍等于全库重算指纹，收益不值）。
    """
    return hashlib.md5(path.read_bytes()).hexdigest().upper()[:12]


if __name__ == "__main__":
    print("engine_io 工具：atomic_write / run / run_json / is_parrot / parse_patch / apply_patch / prefix_hash")
