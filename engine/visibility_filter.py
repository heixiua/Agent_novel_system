#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""visibility_filter.py —— C89 对AI隐藏 / 按卷渐进开放（2026-11-30 用户拍板后落地）

## 用户拍板的口径（原话）
> "角色藏心事喂给AI，也可能会写入文章里面，然后被我们的质检项目抓到然后反工，
>  确实就是取决于，这个内容要不要让读者知道，所以马良这个是对的"

## 两个维度，语义不同，必须分开
1. **hiding（角色藏的心事）** —— 角色自己知道但瞒着别人。
   → **照常喂给 AI**。AI 要据此写出角色的隐瞒行为（说话绕、动作回避）。
   → 这是写作素材，不是"对 AI 隐藏"。

2. **hiddenFromAi（作者藏牌）** —— 作者知道但**不想让 AI 知道**（防剧透、防 AI 提前写漏）。
   → **不装配进任何 AI 上下文**。马良原文："开启后，该条目不会装配进任何 AI 上下文。"

3. **revealVolume（按卷渐进开放）** —— 马良："仅当小说最新进度到达所选卷时，才对 AI 可见。"
   → 当前写作卷 < revealVolume 时**不注入**；到达后才注入。

## 判定优先级（确定性，不靠 AI 自觉）
  hiddenFromAi=True            → 永不注入（最高优先）
  revealVolume > currentVolume → 不注入（还没到）
  否则                          → 注入

## 用法
  from visibility_filter import is_visible, filter_items, explain
  is_visible({"hiddenFromAi": True}, current_volume=3)  # False
  filter_items(items, current_volume=3)                 # 只留可见的
"""
from __future__ import annotations


def _truthy(v) -> bool:
    """兼容 bool / "true" / "1" / "yes" 等写法。"""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "y", "是", "开")
    return False


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def is_visible(item: dict, current_volume: int | None = None) -> bool:
    """单条是否可注入 AI 上下文。规则见模块 docstring 的优先级。"""
    if not isinstance(item, dict):
        return True

    # ① 作者藏牌：永不注入
    if _truthy(item.get("hiddenFromAi")) or _truthy(item.get("hidden_from_ai")):
        return False

    # ② 按卷渐进：还没到那一卷就不注入
    reveal = _as_int(item.get("revealVolume") or item.get("reveal_volume"))
    if reveal is not None and current_volume is not None:
        if current_volume < reveal:
            return False

    return True


def filter_items(items, current_volume: int | None = None) -> list:
    """过滤一组条目，只留可注入的。"""
    if not items:
        return []
    return [x for x in items if is_visible(x, current_volume)]


def explain(item: dict, current_volume: int | None = None) -> str:
    """给 UI / 日志用：说清这条为什么可见/不可见（不静默）。"""
    if not isinstance(item, dict):
        return "非对象，默认可见"
    if _truthy(item.get("hiddenFromAi")) or _truthy(item.get("hidden_from_ai")):
        return "对AI隐藏（作者藏牌，不装配进任何 AI 上下文）"
    reveal = _as_int(item.get("revealVolume") or item.get("reveal_volume"))
    if reveal is not None and current_volume is not None and current_volume < reveal:
        return f"按卷渐进：第{reveal}卷才开放，当前第{current_volume}卷，暂不注入"
    if reveal is not None:
        return f"按卷渐进：已到第{reveal}卷，可见"
    return "可见"


def summarize(items, current_volume: int | None = None) -> dict:
    """统计：多少条可见、多少条被隐藏/未到卷（供注入清单打印）。"""
    total = len(items or [])
    vis = filter_items(items, current_volume)
    hidden = [x for x in (items or [])
              if isinstance(x, dict) and (_truthy(x.get("hiddenFromAi")) or _truthy(x.get("hidden_from_ai")))]
    not_yet = [x for x in (items or [])
               if isinstance(x, dict) and not (_truthy(x.get("hiddenFromAi")) or _truthy(x.get("hidden_from_ai")))
               and (_as_int(x.get("revealVolume") or x.get("reveal_volume")) or 0) > (current_volume or 0)]
    return {"total": total, "visible": len(vis), "hidden_from_ai": len(hidden),
            "not_reached_volume": len(not_yet)}


if __name__ == "__main__":
    # 自测：三条规则各验一次
    cases = [
        ({"id": "A", "content": "正常设定"}, 3, True),
        ({"id": "B", "content": "作者藏牌", "hiddenFromAi": True}, 3, False),
        ({"id": "C", "content": "第5卷才揭", "revealVolume": 5}, 3, False),
        ({"id": "D", "content": "第2卷已开", "revealVolume": 2}, 3, True),
        ({"id": "E", "content": "字符串true", "hiddenFromAi": "true"}, 3, False),
    ]
    ok = True
    for item, vol, expect in cases:
        got = is_visible(item, vol)
        flag = "OK " if got == expect else "FAIL"
        if got != expect:
            ok = False
        print(f"{flag} {item['id']} vol={vol} visible={got} expect={expect} :: {explain(item, vol)}")
    print("\nALL PASS" if ok else "\nHAS FAILURE")
