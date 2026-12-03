"""HTTP 层：路由分发与各业务域 handler。

注意：包名不能叫 http（与标准库 http.server 冲突，会导致 ImportError）。
"""
from .router import dispatch, HANDLERS

__all__ = ["dispatch", "HANDLERS"]
