"""Prompt 注册制 · 注册表

为什么要有这个：
  之前所有 prompt 都是散在各处手写的字符串（ai_helper.py 里内联、tools/*.py 里 SYS=...），
  后果是：①改一个不知道影响谁 ②没有版本 ③没法 A/B ④没法统计成本 ⑤重复造轮子。

规则（对应 AGENTS.md 与参考项目 BizNovelStudio 的 Prompt Governance）：
  1. 所有产品级 prompt 必须定义在 prompting/assets/<family>/ 下
  2. 必须在本文件 register 登记：id / version / task_type / output_schema(可选)
  3. 禁止在 service 代码里内联写 system prompt
  4. 改 prompt 必须升 version，不能静默改
"""
from __future__ import annotations
import hashlib
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class PromptAsset:
    """一份可版本化的 prompt。"""
    id: str                       # 唯一 id，形如 "rewrite.selection"
    version: str                  # 语义版本，改 prompt 必须升
    task_type: str                # 任务类型：rewrite / review / extract / generate / plan
    build: Callable[..., str]     # 构造函数，接收业务参数，返回完整 system prompt
    description: str = ""
    output_schema: dict | None = None    # 结构化输出的 schema（可选）
    family: str = ""                     # 所属家族（目录名）

    def render(self, **kwargs) -> str:
        return self.build(**kwargs)

    @property
    def digest(self) -> str:
        """prompt 内容的指纹，用于审计'这次生成用的是哪个版本'。"""
        sample = ""
        try:
            sample = self.build()
        except Exception:
            sample = self.build.__doc__ or ""
        return hashlib.sha256(f"{self.id}@{self.version}:{sample}".encode()).hexdigest()[:12]


_REGISTRY: dict[str, PromptAsset] = {}


def register(asset: PromptAsset) -> PromptAsset:
    if asset.id in _REGISTRY:
        old = _REGISTRY[asset.id]
        if old.version == asset.version and old is not asset:
            raise ValueError(
                f"prompt '{asset.id}' 版本 {asset.version} 已存在；"
                f"改 prompt 必须升版本（当前冲突：{old.version}）"
            )
    _REGISTRY[asset.id] = asset
    return asset


def get(prompt_id: str) -> PromptAsset:
    if prompt_id not in _REGISTRY:
        raise KeyError(
            f"prompt '{prompt_id}' 未注册。已注册：{sorted(_REGISTRY)}"
        )
    return _REGISTRY[prompt_id]


def render(prompt_id: str, **kwargs) -> str:
    return get(prompt_id).render(**kwargs)


def list_all() -> list[dict]:
    return [
        {"id": a.id, "version": a.version, "task_type": a.task_type,
         "family": a.family, "description": a.description,
         "has_schema": a.output_schema is not None, "digest": a.digest}
        for a in sorted(_REGISTRY.values(), key=lambda x: x.id)
    ]


def audit() -> dict:
    """给 UI / 审计用：当前注册了哪些 prompt、各是什么版本。"""
    return {"count": len(_REGISTRY), "prompts": list_all()}


# ---------------------------------------------------------------------------
# 自动导入所有 assets（放在文件末尾，避免循环导入）
# ---------------------------------------------------------------------------
def _autoload():
    from .assets import rewrite, generate, review, extract, chat  # noqa: F401
    # continue 是关键字，不能用常规 import 语法，用 importlib 加载
    import importlib
    importlib.import_module(".assets.continue", __package__)


_autoload()
