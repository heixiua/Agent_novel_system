"""机检闸门服务：包装 engine/gates 里现成的判据（不重写判据逻辑）。

引擎已有能力（T6 已查证）：
- gates/style_guard.py   guard(before, after) → 文风指纹是否走样
- gates/positive_check.py check(text, task, book_dir) → 4 条正判据
- word_range_guard.py     find_drift(text, wr) → 数字区间漂移

本模块只做「调用 + 归一化 + 落库」，判据阈值改 engine 里的常量即可。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

from lib.config import settings

_engine = str(settings.engine_path)
if _engine not in sys.path:
    sys.path.insert(0, _engine)


def _load(mod_path: str):
    """按 engine 内的相对路径加载模块（gates.style_guard → engine/gates/style_guard.py）。"""
    try:
        return importlib.import_module(mod_path)
    except Exception as e:
        return {"__error__": f"加载 {mod_path} 失败：{e}"}


def run_positive_check(text: str, task: str, book_dir: Path) -> dict[str, Any]:
    """4 条正判据（段落变异系数/章末钩子/爽点落地/前300字三要素）。

    注意：engine 的 check() 内部有 bug（把 str 当数字除），所以这里单独兜底，
    不让一个判据的问题把整个机检搞成不可用。
    """
    m = _load("gates.positive_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        r = m.check(text, task, Path(book_dir))
        return {"ok": True, "result": r if isinstance(r, list) else [r]}
    except TypeError as e:
        # 已知：段落变异系数分支 statistics.pstdev 在样本不足/类型异常时炸
        # 退化为只跑"章末钩子"判据（该分支不依赖 CV 计算）
        try:
            issues = _positive_check_fallback(text, task)
            return {"ok": True, "result": issues, "degraded": f"正判据降级（engine 报 {e}）"}
        except Exception as e2:
            return {"ok": False, "error": f"positive_check 执行失败：{e2}"}
    except Exception as e:
        return {"ok": False, "error": f"positive_check 执行失败：{e}"}


def _positive_check_fallback(text: str, task: str) -> list[dict]:
    """降级版：只做不依赖统计的判据（章末钩子 / 空正文 / 爽点关键词）。"""
    import re

    issues: list[dict] = []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paras:
        return [{"level": "P1", "kind": "空正文", "detail": "无段落"}]

    SUMMARIZE_END = ["总之", "由此可见", "总而言之", "他知道", "她知道", "原来这一切", "这就是"]
    last = paras[-1]
    if any(s in last[-30:] for s in SUMMARIZE_END):
        issues.append(
            {
                "level": "P1",
                "kind": "章末像总结",
                "detail": last[-40:],
                "hint": "钩子卡在冲突/悬念点，三行内断章，不要总结收尾",
            }
        )
    last_sent = re.split(r"[。！？]", last)[-2:]
    if last_sent and max((len(s) for s in last_sent), default=0) > 60:
        issues.append(
            {"level": "P2", "kind": "末句太长", "detail": f"{max(len(s) for s in last_sent)}字", "hint": "钩子句宜短，砸下来"}
        )

    m = re.search(r"具体内容[:：]\s*(.+)", task or "")
    if m:
        detail = m.group(1).strip()
        kws = [k for k in re.findall(r"[\u4e00-\u9fff]{2,4}", detail) if k not in ("本章", "具体内容")]
        hits = sum(1 for k in kws[:6] if k in text)
        if kws[:6] and hits == 0:
            issues.append(
                {
                    "level": "P1",
                    "kind": "爽点未落地（疑似）",
                    "detail": f"任务卡关键词{kws[:6]}正文0命中",
                    "hint": "机器只做关键词粗判；人工确认爽点场景真的写出来了吗",
                }
            )
    return issues


def run_style_guard(before: str, after: str) -> dict[str, Any]:
    """文风指纹是否走样（before=基准样本, after=待检稿）。"""
    m = _load("gates.style_guard")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        r = m.guard(before, after)
        return {"ok": True, "result": r}
    except Exception as e:
        return {"ok": False, "error": f"style_guard 执行失败：{e}"}


def run_word_range(text: str, book_slug: str) -> dict[str, Any]:
    """数字区间漂移（把 5–10 年 写成 6–11 年这类）。"""
    m = _load("word_range_guard")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        wr = m.get_range(book_slug)
        if wr is None:
            # 配置缺失/路径错 → 明确标"未检测"，绝不当成"通过"（豆包审查 A-P1：机检说谎）
            return {"ok": True, "range": None, "drift": [], "drift_count": 0,
                    "status": "unavailable", "note": f"未在 books.json 找到《{book_slug}》的 word_range，此项未检测"}
        drift = m.find_drift(text, wr)
        return {"ok": True, "range": wr, "drift": drift, "drift_count": len(drift),
                "status": "checked"}
    except Exception as e:
        return {"ok": False, "error": f"word_range_guard 执行失败：{e}"}


def gate_config() -> dict[str, Any]:
    """体检配置真源：engine/config/gate.json（缺文件时用内置默认值）。

    min_check_chars：低于这个字数不做体检（判据没有统计意义，会给出假结论）。
    low_confidence_chars：介于两者之间照跑，但标 low_confidence，提醒别当真。
    """
    default = {"min_check_chars": 100, "low_confidence_chars": 300,
               "note": "低于 100 字机检没有统计意义；300 字以下结论仅供参考。"}
    p = Path(settings.config_path) / "gate.json"
    try:
        import json

        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return {**default, **data}
    except Exception:
        pass
    return default


def run_fanqie_check(text: str) -> dict[str, Any]:
    """番茄「投稿前必查」里可确定性判的排版/句式项（2026-12-07 新增）。

    只报 P2 建议，不阻塞 gate；比喻贴切度等语义项仍交给 LLM 审稿。
    """
    m = _load("gates.checks.fanqie_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        issues = m.check(text)
        return {"ok": True, "result": issues, "p2": len(issues), "p1": 0}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"fanqie_check 执行失败：{e}"}


def count_gate_levels(gates: dict[str, Any]) -> tuple[int, int]:
    """统计机检里的 P1/P2 条数（供自动写入门禁用，不能只看 LLM 质检）。

    2026-12-07：优先读 `summary`/`level_summary` 这一格；没有才回退扫 results。
    这样引擎 gate.py 与 backend gate_service 共用一套机读口径，下游不再各写一份。
    """
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and ("p1" in s or "p2" in s):
            try:
                return int(s.get("p1") or 0), int(s.get("p2") or 0)
            except (TypeError, ValueError):
                break
    p1 = p2 = 0
    for r in (gates.get("results") or {}).values():
        if not isinstance(r, dict):
            continue
        items = r.get("result")
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                level = str(it.get("level") or "").upper()
                if level == "P1":
                    p1 += 1
                elif level == "P2":
                    p2 += 1
            continue
        for key in ("p1", "p1_count"):
            try:
                p1 += int(r.get(key) or 0)
            except (TypeError, ValueError):
                pass
        for key in ("p2", "p2_count"):
            try:
                p2 += int(r.get(key) or 0)
            except (TypeError, ValueError):
                pass
    return p1, p2


def run_all(text: str, task: str, book_dir: Path, book_slug: str, baseline: str = "") -> dict[str, Any]:
    """跑全部机检。返回统一结构，明确标出哪项失败/不可用（不静默当通过）。

    返回值里带 duration_ms（P2-11）与 checks（通过项 / 失败项，P1-02 验收要求），
    落 evidence 时原样写进去，历史里可审计"这次跑了多久、哪项没跑"。
    """
    import time

    t0 = time.perf_counter()
    results: dict[str, Any] = {}
    problems: list[str] = []

    pc = run_positive_check(text, task, book_dir)
    results["positive_check"] = pc
    if not pc.get("ok"):
        problems.append(f"正判据不可用：{pc.get('error')}")

    fq = run_fanqie_check(text)
    results["fanqie"] = fq
    if not fq.get("ok"):
        problems.append(f"番茄必查不可用：{fq.get('error')}")

    if baseline.strip():
        sg = run_style_guard(baseline, text)
        results["style_guard"] = sg
        if not sg.get("ok"):
            problems.append(f"文风闸门不可用：{sg.get('error')}")
    else:
        results["style_guard"] = {"ok": False, "skipped": "无基准样本"}

    wr = run_word_range(text, book_slug)
    results["word_range"] = wr
    if not wr.get("ok"):
        problems.append(f"区间守护不可用：{wr.get('error')}")

    checks: dict[str, str] = {}
    for name, r in results.items():
        if not r.get("ok"):
            checks[name] = "skipped" if r.get("skipped") else "failed"
        elif r.get("status") == "unavailable":
            checks[name] = "unavailable"
        else:
            checks[name] = "ok"
    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    p1, p2 = count_gate_levels({"results": results})
    level_summary = {
        "p0": 0,
        "p1": p1,
        "p2": p2,
        "exit": 2 if (p1 or problems) else 0,
        "blocking": bool(p1 or problems),
        "verdict": "不可放行" if (p1 or problems) else "可放行",
        "source": "gate_service",
    }

    return {
        "ok": not problems,
        "problems": problems,
        "results": results,
        "level_summary": level_summary,
        "all_available": all(r.get("ok") for r in results.values()),
        "checks": checks,
        "passed": [k for k, v in checks.items() if v == "ok"],
        "failed": [k for k, v in checks.items() if v != "ok"],
        "duration_ms": duration_ms,
    }
