"""Prompt 注册制包。所有产品级 prompt 的唯一入口。"""
from .registry import PromptAsset, register, get, render, list_all, audit

__all__ = ["PromptAsset", "register", "get", "render", "list_all", "audit"]
