"""Prompt 注册制（地基规则 1：prompt 不许内联）。

设计：
- prompt 真源在 `prompts/` 目录的 .md 文件（可读可改可 git）
- 文件头用 YAML-ish frontmatter 声明 id / version / role / vars
- 代码里用 `get_prompt(id).render(**vars)` 取用，改 prompt 必须升 version
- 内容指纹用于审计（改了哪版一目了然）

为什么不用 f-string 内联：
- 内联 prompt 散落各处，改一处忘一处
- 无法版本管理，出问题查不到是哪个版本的 prompt
- 无法注入"禁重复清单"等动态变量而不污染代码
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _find_prompt_dir() -> Path:
    """多路径探测 prompts 目录（打包后 __file__ 未必能解析到 datas 目录）。

    优先级：
    1. 源码旁 prompts/（开发态）
    2. sys._MEIPASS/server/prompting/prompts（PyInstaller datas）
    3. 环境变量 NOVEL_PROMPT_DIR
    4. NOVEL_ENGINE_DIR 的同级 server/prompting/prompts
    """
    here = Path(__file__).resolve().parent / "prompts"
    candidates = [
        Path(os.environ.get("NOVEL_PROMPT_DIR", "")) if os.environ.get("NOVEL_PROMPT_DIR") else None,
        here,
        Path(getattr(sys, "_MEIPASS", "")) / "server/prompting/prompts" if getattr(sys, "_MEIPASS", None) else None,
    ]
    eng = os.environ.get("NOVEL_ENGINE_DIR", "")
    if eng:
        candidates.append(Path(eng).parent / "server/prompting/prompts")
    for c in candidates:
        if c and c.is_dir() and any(c.glob("*.md")):
            return c
    return here  # 兜底（错误会在 _registry 里明确报出来）


PROMPT_DIR = _find_prompt_dir()


@dataclass(frozen=True)
class PromptAsset:
    """一个已注册的 prompt。"""

    id: str
    version: str
    role: str
    body: str
    vars: tuple[str, ...] = field(default_factory=tuple)
    source: str = ""

    @property
    def fingerprint(self) -> str:
        """返回 prompt 正文的 sha256 前 12 位指纹。"""
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()[:12]

    def render(self, **kw: object) -> str:
        """用 {{var}} 占位符渲染。缺变量直接报错，不静默留空。"""
        out = self.body
        for name in self.vars:
            if name not in kw:
                raise KeyError(f"prompt {self.id} 缺变量：{name}（需要：{', '.join(self.vars)}）")
            out = out.replace("{{" + name + "}}", str(kw[name]))
        # 渲染后若还有未替换的占位符，说明 vars 声明不全 —— 显式报错
        left = re.findall(r"\{\{([a-z_][a-z0-9_]*)\}\}", out)
        if left:
            raise ValueError(f"prompt {self.id} 有未声明变量：{sorted(set(left))}")
        return out


def _parse(path: Path) -> PromptAsset:
    raw = path.read_text(encoding="utf-8-sig")
    meta: dict[str, str] = {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end() :]
    else:
        body = raw

    pid = meta.get("id") or path.stem
    version = meta.get("version") or "0"
    role = meta.get("role") or "default"
    vars_raw = meta.get("vars") or ""
    vars_tuple = tuple(v.strip() for v in vars_raw.split(",") if v.strip())

    return PromptAsset(
        id=pid,
        version=version,
        role=role,
        body=body.strip("\n"),
        vars=vars_tuple,
        source=str(path.relative_to(PROMPT_DIR.parent.parent)) if PROMPT_DIR.parent.parent in path.parents else path.name,
    )


@lru_cache(maxsize=1)
def _registry() -> dict[str, PromptAsset]:
    reg: dict[str, PromptAsset] = {}
    if not PROMPT_DIR.is_dir():
        return reg
    for p in sorted(PROMPT_DIR.glob("*.md")):
        try:
            asset = _parse(p)
        except Exception as e:  # 解析失败不静默跳过，要能在健康检查里看到
            raise RuntimeError(f"prompt 解析失败：{p.name} — {e}") from e
        if asset.id in reg:
            raise RuntimeError(f"prompt id 重复：{asset.id}（{p.name}）")
        reg[asset.id] = asset
    return reg


def list_prompts() -> list[dict]:
    """列出所有已注册 prompt（给健康检查/调试用）。"""
    return [
        {"id": a.id, "version": a.version, "role": a.role, "vars": list(a.vars), "fingerprint": a.fingerprint}
        for a in sorted(_registry().values(), key=lambda x: x.id)
    ]


def get_prompt(pid: str) -> PromptAsset:
    """按 id 取已注册 prompt，未注册抛 KeyError。"""
    reg = _registry()
    if pid not in reg:
        raise KeyError(f"未注册的 prompt：{pid}（已注册：{', '.join(sorted(reg)) or '无'}）")
    return reg[pid]


def reload_prompts() -> int:
    """热重载（改完 prompt 文件不用重启服务）。"""
    _registry.cache_clear()
    return len(_registry())
