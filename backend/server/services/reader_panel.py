"""读者评审团（2026-12-10 新增）。

**目的**：把"人读"从一次性主观判断变成可统计的信号。
**边界**：
- 评测 agent **只读不写正文**，绝不自动返工（T1：评测与修改分离）
- 10 个**不同 persona**（不是同一模型重复 10 次）——多样性来自视角，稳定性来自频次
- 聚合后写 `canon/读者反馈.json`；只有 ≥7/10 的共识才进「读者契约」硬约束
- 高频**技术层**项（能代码检测的）转成 gate 候选；**内容层**项注入后续章，已写章不返工

**模型**：用 agnes（5 个 key 轮换，`.env` 里已有）；失败不阻断，记录成功数。
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

# 10 个真实读者画像：口味/耐心/关注点都不同，避免同模型重复采样出一个声音。
PERSONAS: tuple[dict[str, str], ...] = (
    {"name": "十年老书虫", "desc": "看过上千本网文，专挑逻辑硬伤和套路；开篇 3 页不立住主角就弃。喜欢慢热铺垫，但讨厌数字复读。"},
    {"name": "快节奏爽文读者", "desc": "只追爽点和钩子，3000 字内没有明确目标就划走。对'主角到底图什么'极敏感，不关心文笔。"},
    {"name": "出版编辑", "desc": "按纸质出版标准看：语言是否干净、视角是否统一、有没有 AI 味和旁白说破。愿意慢读，但一眼挑出技术错误。"},
    {"name": "历史题材爱好者", "desc": "懂古代吏治、税赋、文书流程。制度词和数目一错就出戏；喜欢账里藏案、小人物算计。"},
    {"name": "女性读者", "desc": "看人物关系和情绪层次。对'女性角色只是一组数字'零容忍；主角心理太薄会共情不上。"},
    {"name": "挑刺型读者", "desc": "专门找矛盾：时间对不对、动作连不连、定的规矩守没守。找到一处就截图发帖吐槽。"},
    {"name": "续读型读者", "desc": "只要一个钩子就愿意翻页。不太挑文笔，但讨厌章末用烂大街动作收尾（如'压灯芯'）。"},
    {"name": "悬疑爱好者", "desc": "只看信息差和推理：读者能不能自己算出答案？靠主角嘴说'不对'算作弊，会直接弃。"},
    {"name": "低耐心新读者", "desc": "第一次看这类题材，背景知识少。旁白解释设定能接受，但'跳来跳去'和'不知道替谁着急'会立刻关。"},
    {"name": "老网文作者", "desc": "同行视角，看章节功能和商业节奏：这一章兑现了什么、透支了什么、下一章有没有理由翻。评价刻薄但准确。"},
)

TECH_TYPES = {"数字复读", "旁白说破", "场景跳跃", "逻辑自曝", "节奏拖沓", "声纹不清", "章末无力"}
# 能代码检测的 → 技术层；其余（欲望/共情/人物）→ 内容层


def _call_one(persona: dict, chapter_text: str, chapter_no: int, model: str) -> dict:
    """调一个 persona 的评测。失败返回带 error 的空结果，不拖垮整体。"""
    try:
        from server.prompting.registry import get_prompt
        from server.services import llm_service

        pr = get_prompt("reader_panel").render(
            persona=persona["name"], persona_desc=persona["desc"],
            chapter_text=chapter_text[:20000], chapter_no=chapter_no)
        r = llm_service._chat("qc", [{"role": "user", "content": pr}],
                              max_tokens=2500, timeout=180, model=model)
        if not r.get("ok"):
            return {"persona": persona["name"], "error": str(r.get("error"))[:120]}
        raw = str(r.get("text") or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
        data: Any = None
        try:
            data = json.loads(raw)
        except Exception:
            m = re.search(r"\{.*\}", raw, re.S)
            if m:
                try:
                    data = json.loads(m.group(0))
                except Exception:
                    pass
        if not isinstance(data, dict):
            return {"persona": persona["name"], "error": "评测返回非法 JSON", "raw": raw[:200]}
        return {
            "persona": persona["name"],
            "would_continue": bool(data.get("would_continue")),
            "continue_reason": str(data.get("continue_reason") or "")[:300],
            "stop_point": str(data.get("stop_point") or "")[:200],
            "top_problems": data.get("top_problems") if isinstance(data.get("top_problems"), list) else [],
            "highlights": data.get("highlights") if isinstance(data.get("highlights"), list) else [],
        }
    except Exception as e:  # noqa: BLE001
        return {"persona": persona["name"], "error": f"{type(e).__name__}: {e}"[:160]}


def _norm_quote(s: str) -> str:
    """归一化引用，用于跨 persona 聚合同一问题。"""
    s = re.sub(r"[\s，。、！？；：\"'“”‘’《》<>,.!?;:]", "", str(s or ""))
    return s[:24]


def aggregate(results: list[dict], total: int) -> dict:
    """聚合：按**标准标签**计频次（不是按引用字面，读者引的原文各不相同）。"""
    valid = [r for r in results if not r.get("error")]
    cont = sum(1 for r in valid if r.get("would_continue"))
    n = len(valid)

    prob: dict[str, dict] = {}
    hi: dict[str, dict] = {}

    def bump(store: dict, tag: str, item: dict) -> None:
        """每个 (tag, persona) 只计 1 次——一个读者在同一类问题上说三遍也是一票。"""
        if not tag:
            return
        persona = str(item.get("persona") or "?")
        rec = store.setdefault(tag, {"count": 0, "voters": set(), "examples": [], "levels": [], "fixes": []})
        if persona in rec["voters"]:
            return                      # 同读者同 tag 去重
        rec["voters"].add(persona)
        rec["count"] += 1
        q = str(item.get("quote") or "").strip()
        if q and q.lower() != "none" and len(rec["examples"]) < 3:
            rec["examples"].append({
                "persona": persona,
                "quote": q[:60],
                "why": str(item.get("why") or "")[:180],
            })
        if item.get("level"):
            rec["levels"].append(str(item["level"]))
        if item.get("fix"):
            rec["fixes"].append(str(item["fix"])[:150])

    for r in valid:
        persona = r.get("persona")
        for item in r.get("top_problems") or []:
            if not isinstance(item, dict):
                continue
            tags = item.get("tags") or []
            if not isinstance(tags, list):
                tags = [tags]
            for t in tags:
                bump(prob, str(t).strip(), {**item, "persona": persona})
        for item in r.get("highlights") or []:
            if not isinstance(item, dict):
                continue
            tags = item.get("tags") or []
            if not isinstance(tags, list):
                tags = [tags]
            for t in tags:
                bump(hi, str(t).strip(), {**item, "persona": persona})

    def pack(store: dict, *, disposition: bool) -> list[dict]:
        """把读者问题聚合表打包成排序列表（含占比/层级/处置）。"""
        out = []
        for tag, rec in sorted(store.items(), key=lambda kv: -kv[1]["count"]):
            lv = Counter(rec["levels"]).most_common(1)[0][0] if rec["levels"] else "P2"
            fix = rec["fixes"][0] if rec["fixes"] else ""
            cnt = rec["count"]
            out.append({
                "tag": tag, "count": cnt,
                "ratio": round(cnt / n * 100, 1) if n else 0,
                "level": lv,
                "why": rec["examples"][0]["why"] if rec["examples"] else "",
                "fix": fix,
                "examples": rec["examples"],
                "layer": "技术层" if tag in TECH_TYPES else "内容层",
                # ≥7 共识进契约；3–6 只观察
                "disposition": ("契约" if cnt >= 7 else ("观察" if cnt >= 3 else "丢弃"))
                if disposition else ("保留" if cnt >= 7 else "观察"),
            })
        return out

    problems = pack(prob, disposition=True)
    highlights = pack(hi, disposition=False)
    return {
        "ok": True,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "personas_total": total,
        "valid": n,
        "would_continue": cont,
        "continue_ratio": round(cont / n * 100, 1) if n else 0,
        "reader_contract": [p for p in problems if p["disposition"] == "契约" and p["layer"] == "内容层"],
        "gate_candidates": [p for p in problems if p["disposition"] == "契约" and p["layer"] == "技术层"],
        "observations": [p for p in problems if p["disposition"] == "观察"],
        "highlights": [h for h in highlights if h["disposition"] == "保留"],
        "all_problems": problems,
        "all_highlights": highlights,
        "results": results,
    }


def run_reader_panel(text: str, chapter_no: int, book_root: Path,
                     *, model: str = "", workers: int = 5) -> dict:
    """跑完整评审团：10 persona → 聚合 → 落 canon/读者反馈.json。"""
    if not (text or "").strip():
        return {"ok": False, "error": "正文为空"}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_call_one, p, text, chapter_no, model) for p in PERSONAS]
        results = []
        for f in as_completed(futs):
            try:
                results.append(f.result())
            except Exception as e:  # noqa: BLE001
                results.append({"persona": "?", "error": str(e)[:100]})
    # 保持 persona 顺序，便于对照
    order = {p["name"]: i for i, p in enumerate(PERSONAS)}
    results.sort(key=lambda r: order.get(str(r.get("persona") or ""), 99))

    report = aggregate(results, len(PERSONAS))

    # 落盘（读回校验 T3）
    out = book_root / "canon" / "读者反馈.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    out.write_text(payload, encoding="utf-8")
    if out.read_text(encoding="utf-8") != payload:
        return {"ok": False, "error": "读者反馈落盘读回不一致"}
    report["saved_to"] = "canon/读者反馈.json"
    return report
