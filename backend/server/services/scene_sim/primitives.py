"""SceneSim 基础设施：错误类型、ChatFn 与 T3 写盘读回校验。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable


class SceneSimError(RuntimeError):
    """场景模拟的可读失败（不是程序崩溃）。"""


class SceneSimCancelled(SceneSimError):
    """用户取消。"""


ChatFn = Callable[..., dict[str, Any]]


def json_text(obj: Any) -> str:
    """把对象序列化为缩进 JSON 文本。"""
    return json.dumps(obj, ensure_ascii=False, indent=2)


def write_json_verified(path: Path, obj: Any) -> None:
    """T3：写盘后读回，不一致直接报错。"""
    text = json_text(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != text:
        raise SceneSimError(f"写入后读回不一致：{path}")