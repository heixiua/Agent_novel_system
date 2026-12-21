"""场景模拟（SceneSim）：让角色 agent 在同一个 SceneState 里轮流说话/做事，
再由独立的叙述者（Composer）把事件日志写成正文。

设计边界（2026-12-09）：
- **共享的是舞台状态，不是上下文**：角色只拿 `observe(actor)` 的切片，
  不拿全量 transcript，也不知道别人的私密字段。
- **Director 只排话轮，不写台词**：第一版用确定性规则选下一个说话的人，
  不额外引入一个 LLM 导演，保证可复现、便宜、可取消。
- **角色 agent 只出结构化回合**：动作意图 + 台词 + 目的 + 潜台词；
  旁白/环境/动作描写/POV 内心由 Composer 统一写，避免四种文风直接拼接。
- **事件日志落盘**：`drafts/scene_第NN章_plan.json` / `..._events.json`，
  正文仍由现有草稿/采纳/机检链路处理。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from lib.config import settings
from lib.path_safety import safe_join
from server.prompting.registry import get_prompt
from server.services import llm_service
from server.services.node_runner import node_retry_limit, run_node_with_retry

_ENGINE = str(settings.engine_path)
if _ENGINE not in sys.path:
    sys.path.insert(0, _ENGINE)

from gates.checks.character_voice_check import parse_voice_flags  # noqa: E402

from server.services.scene_sim.primitives import (
    ChatFn,
    SceneSimCancelled,
    SceneSimError,
    write_json_verified as _write_json_verified,
)
from server.services.scene_sim.world import (
    as_list as _as_list,
    clean_text as _text,
    load_characters,
    load_numbers,
    load_world_relations,
    numbers_text as _numbers_text,
    read_text as _read,
    relations_for_scene,
    relations_text,
)



from server.services.scene_sim.memory import (
    ChapterRunMemory,
    _combined_memory_text,
    _looks_like_promise,
    _memory_path,
    _memory_text,
    _public_characters_block,
    _save_memory_chapter,
    _strip_withheld,
    _visible_to,
    _withheld_text,
    bootstrap_character_memory,
    load_character_memories,
    write_character_memory_from_events,
)
from server.services.scene_sim.tension import (
    normalize_pass_reason,
    silence_text,
)
from server.services.scene_memory_cross_chapter import (
    load_prev_chapter_memory,
    merge_into_context,
)
from server.services.scene_relationship_state import (
    load_relationship_state,
    state_relations_text,
    write_relationship_changes,
)




def _voice_samples(c: dict[str, Any]) -> list[str]:
    """角色口气样本（正面示范句）；老卡没有该字段时返回空数组，向后兼容。"""
    raw = c.get("voice_samples")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _char_card(c: dict[str, Any]) -> dict[str, Any]:
    """角色卡全文（只给本人，不给其他角色）。"""
    return {
        "name": _text(c.get("id") or c.get("name")),
        "role": _text(c.get("role")),
        "description": _text(c.get("description")),
        "voice": _text(c.get("voice")),
        "voice_samples": _voice_samples(c),
        "syntax_ban": _text(c.get("syntax_ban")),
        "want_deep": _text(c.get("want_deep")),
        "believes_wrong": _text(c.get("believes_wrong")),
        "weakness_bait": _text(c.get("weakness_bait")),
        "tension": _text(c.get("tension")),
    }


def _public_card(c: dict[str, Any]) -> dict[str, Any]:
    """别人能看到的公开信息（不含私密动机/盲区/软肋）。"""
    return {
        "name": _text(c.get("id") or c.get("name")),
        "role": _text(c.get("role")),
        "description": _text(c.get("description")),
        "voice": _text(c.get("voice")),
        "voice_samples": _voice_samples(c),
        "syntax_ban": _text(c.get("syntax_ban")),
    }


def _characters_block(chars: dict[str, dict[str, Any]]) -> str:
    rows = []
    for c in chars.values():
        rows.append(_char_card(c))
    return json.dumps(rows, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 场景计划
# ---------------------------------------------------------------------------


def _shorten_secret(item: str) -> str:
    """把整句扣留说明压成可原文命中的短词；找不到关键词才退回原句。"""
    s = str(item or "").strip()
    if not s:
        return ""
    keys = [
        ("吞差价", "吞抚恤差价"),
        ("分账", "分账细节"),
        ("病故栏", "病故栏"),
        ("经手人", "认经手人"),
        ("书写机制", "书写机制"),
        ("历年死账", "历年死账"),
    ]
    for probe, term in keys:
        if probe in s:
            return term
    parts = re.split(r"[的与和是否具体被把要到会全、，；:：（）()\-—]", s)
    parts = [re.sub(r"[^\u4e00-\u9fff0-9]", "", p) for p in parts]
    cands = [p for p in parts if 4 <= len(p) <= 12]
    return max(cands, key=len) if cands else s


def _secret_list(items: Any) -> list[str]:
    out: list[str] = []
    for x in items or []:
        term = _shorten_secret(str(x))
        if term and term not in out:
            out.append(term)
    return out


# 阶段AH：拆场回合数下限（对白供给根因修复——单人场被旧的「≤2 回合」封顶，
# 关键场只给 2 回合，角色一问一答就散场，events.line 供给天然不足）。
SCENE_TURNS_MIN = 4      # 每场 max_turns 下限（clamp，不报错；低于它在 plan_warnings 记 P2）
SCENE_TURNS_MAX = 8      # 每场 max_turns 上限（沿用旧上限）
CHAPTER_TURNS_MIN = 24   # 全章 max_turns 合计下限（不足时确定性补回合，仍不超 SCENE_TURNS_MAX）
PLAN_TURNS_WARN_KIND = "拆场·回合过少"


def _normalize_plan(raw: Any, chars: dict[str, dict[str, Any]], chapter: int,
                    structure: Any = "full") -> dict[str, Any]:
    """校验并归一化场景计划；不合法直接报错，不猜。

    阶段AH：每场 max_turns 下限 4（原单人场封顶 2 回合已撤），全章合计 <24 时确定性补回合；
    夹紧/补回合不改剧情，只在 plan_warnings 记 P2「拆场·回合过少」（列场次与原值），供审计。
    阶段AI：structure=minimal 时确定性约束「场景固定 1 场、在场人物 ≤2」；全章 ≥24 回合的
    补回合对单场不适用（单场给 6–8 回合即可，下限 4 仍按 AH 生效）。默认 full 行为零改动。
    """
    from server.services.structure_mode import (
        MINIMAL_MAX_PRESENT,
        MINIMAL_MAX_SCENES,
        STRUCTURE_MINIMAL,
        is_minimal,
        normalize_structure,
    )

    structure = normalize_structure(structure)
    minimal = is_minimal(structure)
    if not isinstance(raw, dict):
        raise SceneSimError("场景计划不是 JSON 对象")
    # 已归一化过的 plan 二次归一化（run_scene_sim L1382）时保留上次的告警，避免丢审计。
    prev_warnings = raw.get("plan_warnings")
    plan_warnings: list[dict[str, Any]] = (
        [dict(w) for w in prev_warnings if isinstance(w, dict)]
        if isinstance(prev_warnings, list) else []
    )
    names = set(chars)
    scenes_raw = raw.get("scenes")
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise SceneSimError("场景计划缺少 scenes 数组")
    if len(scenes_raw) > 6:
        raise SceneSimError(f"场景太多（{len(scenes_raw)} 场），一章最多 6 场")
    if minimal and len(scenes_raw) > MINIMAL_MAX_SCENES:
        raise SceneSimError(
            f"极简模式（structure=minimal）只许 {MINIMAL_MAX_SCENES} 场，你写了 {len(scenes_raw)} 场："
            "把第二件冲突/债务讨债戏/过渡场砍掉，scenes 数组只留 1 场核心冲突"
        )

    pov = _text(raw.get("pov"))
    if not pov:
        # 没有 POV 时取第一个主角/第一个角色，不靠模型自报。
        for c in chars.values():
            if _text(c.get("role")) in ("主角", "PROTAGONIST"):
                pov = _text(c.get("id") or c.get("name"))
                break
        pov = pov or next(iter(chars))
    if pov not in names:
        raise SceneSimError(f"场景计划 POV「{pov}」不在角色表里")

    scenes: list[dict[str, Any]] = []
    for i, s in enumerate(scenes_raw, 1):
        if not isinstance(s, dict):
            raise SceneSimError(f"第 {i} 场不是 JSON 对象")
        present = _as_list(s.get("present"))
        bad = [n for n in present if n not in names]
        if bad:
            raise SceneSimError(f"第 {i} 场在场人物不在角色表：{bad}")
        if not present:
            raise SceneSimError(f"第 {i} 场没有 present")
        if minimal and len(present) > MINIMAL_MAX_PRESENT:
            raise SceneSimError(
                f"极简模式（structure=minimal）第 {i} 场在场人物最多 {MINIMAL_MAX_PRESENT} 人（含 POV），"
                f"你写了 {len(present)} 人：{present}——只留 POV 和 1 个对手/搭档，其余人挪出本场"
            )
        if pov not in present:
            raise SceneSimError(f"第 {i} 场没有 POV「{pov}」在场（本书是第三人称限知，POV 必须在场）")
        goal = _text(s.get("goal"))
        if not goal:
            raise SceneSimError(f"第 {i} 场缺少 goal（本场要验收什么）")
        try:
            max_turns = int(s.get("max_turns") or SCENE_TURNS_MIN)
        except (TypeError, ValueError):
            max_turns = SCENE_TURNS_MIN
        max_turns = min(SCENE_TURNS_MAX, max_turns)
        # 阶段AH：每场回合数下限 4。旧规则把单人场封顶 2 回合（防独白注水），
        # 实测 AA 稿 5 场里有 4 场单人场被压成 2 回合 → events.line 合计只有 379 汉字。
        # 现在单人场同样至少 4 回合（每回合一个动作/发现/自语，不要求都在说话）。
        if max_turns < SCENE_TURNS_MIN:
            orig = max_turns
            max_turns = SCENE_TURNS_MIN
            plan_warnings.append({
                "level": "P2",
                "kind": PLAN_TURNS_WARN_KIND,
                "type": "scene_floor",
                "scene": i,
                "original": orig,
                "clamped": max_turns,
                "detail": f"第{i}场 max_turns={orig} 过少（< {SCENE_TURNS_MIN}），已夹紧到 {SCENE_TURNS_MIN}（原值 {orig}）",
            })
        private = {
            str(k): _text(v)
            for k, v in (s.get("private_notes") or {}).items()
            if str(k) in present and _text(v)
        } if isinstance(s.get("private_notes"), dict) else {}
        scenes.append({
            "id": _text(s.get("id")) or f"s{i}",
            "title": _text(s.get("title")) or f"第{i}场",
            "location": _text(s.get("location")) or "（未写地点）",
            "time": _text(s.get("time")) or "（未写时间）",
            "present": present,
            "goal": goal,
            "conflict": _text(s.get("conflict")),
            "turn": _text(s.get("turn")),
            "result": _text(s.get("result")),
            "max_turns": max_turns,
            "props": _as_list(s.get("props")),
            "must_hit": _as_list(s.get("must_hit")),
            "must_not_say": _secret_list(s.get("must_not_say")),
            "private_notes": private,
        })

    # 阶段AH：全章回合数下限 24 —— 不足时确定性补回合（不改剧情、不改上限 8）。
    # 补的优先级：多人场优先（对话产出更高）→ 当前回合少者优先 → 靠前场次优先；round-robin 分配。
    total_turns = sum(sc["max_turns"] for sc in scenes)
    if total_turns < CHAPTER_TURNS_MIN and not minimal:
        before = [sc["max_turns"] for sc in scenes]
        need = CHAPTER_TURNS_MIN - total_turns
        order = sorted(
            range(len(scenes)),
            key=lambda k: (-len(scenes[k]["present"]), scenes[k]["max_turns"], k),
        )
        # 两轮分配：先把补额用完在多人场（对话产出更高），多人场全到上限 8 仍不足才轮到单人场。
        for group in (
            [k for k in order if len(scenes[k]["present"]) >= 2],
            [k for k in order if len(scenes[k]["present"]) < 2],
        ):
            while need > 0:
                progressed = False
                for k in group:
                    if need <= 0:
                        break
                    if scenes[k]["max_turns"] < SCENE_TURNS_MAX:
                        scenes[k]["max_turns"] += 1
                        need -= 1
                        progressed = True
                if not progressed:
                    break
        changes = [
            {"scene": k + 1, "original": before[k], "clamped": scenes[k]["max_turns"]}
            for k in range(len(scenes)) if scenes[k]["max_turns"] != before[k]
        ]
        if changes:
            plan_warnings.append({
                "level": "P2",
                "kind": PLAN_TURNS_WARN_KIND,
                "type": "chapter_floor",
                "total_before": total_turns,
                "total_after": sum(sc["max_turns"] for sc in scenes),
                "changes": changes,
                "detail": (
                    f"全章 max_turns 合计 {total_turns} < 下限 {CHAPTER_TURNS_MIN}，已补到 "
                    f"{sum(sc['max_turns'] for sc in scenes)}："
                    + "、".join(f"第{c['scene']}场 {c['original']}→{c['clamped']}（原值 {c['original']}）"
                               for c in changes)
                ),
            })

    out = {
        "chapter": int(chapter),
        "pov": pov,
        "scenes": scenes,
        "public_facts": _as_list(raw.get("public_facts")),
        "must_not_say": _secret_list(raw.get("must_not_say")),
        "plan_warnings": plan_warnings,
    }
    if minimal:
        # 只极简模式附带标记，便于真跑/读回审计；默认 full 的返回键与原来逐字一致。
        out["structure"] = STRUCTURE_MINIMAL
    return out


def _hanzi_count(text: str) -> int:
    from server.prompting.style_library import hanzi_count

    return hanzi_count(text)


def _dialogue_hanzi(text: str) -> int:
    """只统计中文引号内的汉字，用来守对白下限。"""
    total = 0
    for m in re.finditer(r"[“「]([^”」]*)[”」]", text or ""):
        total += _hanzi_count(m.group(1))
    return total


def _ensure_dialogue_floor(text: str, scenes: list[SceneState], floor: int = 900) -> tuple[str, int]:
    """阶段Q：对白不足只返回告警差额，不插句、不改正文。

    旧版（2026-12-10）会代码级往正文插「“原话”某某低声接了一句。」凑对白；
    阶段Q（方案3）把量化契约撤出写手后，这类硬插句同样属于“代码替写手补活”，
    降级为差额告警（结果字段 dialogue_shortfall），由 gate/人读决定是否返修。
    """
    cur = _dialogue_hanzi(text)
    return text, max(0, floor - cur)


def _compress_if_over(
    text: str,
    chapter: int,
    model: str,
    chat_fn: ChatFn,
    cancel_check: Callable[[], bool] | None,
) -> str:
    """阶段Q（方案3）：只做硬上限裁剪，不偏置“先删叙述/保对白”。

    超过 hi 时最多 3 轮压缩；只要模型给出更短的非空文本就接受并继续压到 hi 内；
    对白占比不再作为硬守卫（压字数由写手/编辑按信息密度决定，gate 只报结果）。
    """
    floor, hi = 2200, 2800
    cur = text
    for _ in range(3):
        if _hanzi_count(cur) <= hi:
            return cur
        try:
            prompt = get_prompt("scene_compress").render(
                text=cur,
                chapter_number=str(chapter),
            )
            r = chat_fn(
                "writer", [{"role": "user", "content": prompt}],
                max_tokens=16000, timeout=360, model=model,
                cancel_check=cancel_check,
            )
            if r.get("cancelled"):
                raise SceneSimCancelled("用户取消（压缩正文）")
            if not r.get("ok"):
                break
            out = llm_service.strip_code_fence((r.get("text") or "").strip())
            n = _hanzi_count(out)
            if not out or n >= _hanzi_count(cur):
                break                      # 越压越长/空输出：停止，别把稿子弄坏
            cur = out
            if floor <= n <= hi:
                return cur
        except SceneSimCancelled:
            raise
        except Exception:
            # 压缩失败不阻断主链路；原稿交回质检，由机检报超字。
            break
    return cur


def _plan_prompt(
    ctx: dict[str, Any],
    chapter: int,
    chars: dict[str, dict[str, Any]],
    instruction: str,
    numbers: dict[str, Any] | None = None,
    relations: str = "",
    structure: Any = "full",
) -> str:
    from server.services.structure_mode import is_minimal

    card = _pick(ctx, "章纲卡")
    # 阶段AI：极简模式用独立 prompt（1 场 / ≤2 人 / 6–8 回合 / 前 500 字撞规则）；默认走 scene_plan。
    pid = "scene_plan_minimal" if is_minimal(structure) else "scene_plan"
    return get_prompt(pid).render(
        chapter_card=card,
        characters=_characters_block(chars),
        chapter_number=str(chapter),
        instruction=instruction or "（无额外要求；按章纲卡拆场）",
        clock=_pick(ctx, "时间线"),
        numbers=_numbers_text(numbers or {}),
        relations=relations or "（无关系图谱；不要替角色编关系）",
    )


def _retry_suffix(correction: str, prev_raw: str = "", *, limit: int = 3000,
                  tail: str = "只输出修好的完整 JSON，不要解释。") -> str:
    """拼拆场自修复后缀：上次输出（供对照）+ correction 纠偏提示 + 输出要求。"""
    out = "\n\n## 上次输出不合格（只修下面列出的问题，重新输出完整 JSON）\n" + str(correction or "").strip()
    if prev_raw:
        out += "\n\n## 上次输出（供你对照，不要照抄错误）\n" + str(prev_raw)[:limit]
    out += "\n\n" + tail
    return out


def _scene_plan_correction(exc: Exception, raw_text: str, chars: dict[str, dict[str, Any]],
                           structure: Any = "full") -> str:
    """拆场不合格定点纠偏：列角色表名单 + 上次 present 名单 + 你写的 Z 不在其中。

    阶段AI：structure=minimal 时追加极简硬约束（1 场 / ≤2 人 / 6–8 回合 / 前 500 字撞规则）。
    """
    from server.services.structure_mode import is_minimal

    msg = str(exc)
    roster = "、".join(str(k) for k in chars)
    lines = [f"上次输出不合格：{msg}"]
    if is_minimal(structure):
        if "极简模式" in msg and "场" in msg and "只许" in msg:
            lines.append("structure=minimal：scenes 数组只能有 1 场（长度 = 1）——把第二场/债务讨债戏/过渡场删掉，"
                         "把第二件事砍掉，只留 1 场核心冲突。")
        elif "极简模式" in msg and "在场人物最多" in msg:
            lines.append("structure=minimal：每场 present 最多 2 人（含 POV），只留 POV 和 1 个对手/搭档；"
                         "把第三个人写成不在场（或改成动作/旁白），不要用称谓式他人顶替。")
    m = re.search(r"第 (\d+) 场在场人物不在角色表：(\[[^\]]*\])", msg)
    if m:
        bad = re.findall(r"['\"]([^'\"]+)['\"]", m.group(2))
        raw = llm_service.parse_json_loose(llm_service.strip_code_fence(raw_text or ""))
        if isinstance(raw, dict) and isinstance(raw.get("scenes"), list):
            for idx, sc in enumerate(raw["scenes"], 1):
                if isinstance(sc, dict) and sc.get("present"):
                    lines.append(f"第 {idx} 场 present：{sc.get('present')}")
        bad_txt = "、".join(bad) or m.group(2)
        lines.append(
            f"角色表只有这些名字：{roster}；你写的 {bad_txt} 不在角色表（也不在合法 present 名单）里"
            "——逐字改成角色表里的人名，或把该场 present 改成角色表里的人。"
        )
    elif "POV" in msg:
        lines.append(f"角色表只有这些名字：{roster}；pov 必须逐字用角色表人名，且每一场 present 都要包含 pov。")
    elif "scenes" in msg or "JSON" in msg:
        lines.append(
            "只输出合法 JSON 对象：{\"pov\": \"…\", \"scenes\": [{\"id\",\"title\",\"location\",\"time\","
            "\"present\",\"goal\",\"conflict\",\"turn\",\"result\",\"max_turns\",\"props\",\"must_hit\","
            "\"must_not_say\",\"private_notes\"}], \"public_facts\": [], \"must_not_say\": []}；"
            f"present/pov 只能从角色表选：{roster}。"
        )
    else:
        lines.append(f"角色表只有这些名字：{roster}；present/pov 只能从角色表逐字选。")
    return "\n".join(lines)


def build_scene_plan(
    ctx: dict[str, Any],
    chapter: int,
    chars: dict[str, dict[str, Any]],
    instruction: str = "",
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    numbers: dict[str, Any] | None = None,
    relations: str = "",
    retry_log: list[dict[str, Any]] | None = None,
    structure: Any = "full",
) -> dict[str, Any]:
    """用 LLM 调用把章纲卡拆成场景计划；不合格只重跑拆场这一步（带 correction）。

    阶段AI：structure=minimal 用极简拆场 prompt + 极简归一化约束；默认 full 零改动。
    """
    chat_fn = chat_fn or llm_service._chat
    prompt = _plan_prompt(ctx, chapter, chars, instruction, numbers, relations, structure=structure)
    state: dict[str, str] = {"raw": ""}

    def _gen(attempt: int, correction: str) -> str:
        body = prompt if attempt == 1 else prompt + _retry_suffix(correction, state["raw"], limit=3000)
        r = chat_fn(
            "writer", [{"role": "user", "content": body}],
            max_tokens=6000, timeout=300, model=model,
            cancel_check=cancel_check,
        )
        if r.get("cancelled"):
            raise SceneSimCancelled("用户取消（拆场）")
        if not r.get("ok"):
            raise SceneSimError(f"拆场模型调用失败：{r.get('error') or '未知错误'}")
        state["raw"] = r.get("text") or ""
        return state["raw"]

    def _validate(raw_text: str) -> dict[str, Any]:
        raw = llm_service.parse_json_loose(llm_service.strip_code_fence(raw_text))
        try:
            return _normalize_plan(raw, chars, chapter, structure=structure)
        except SceneSimError as e:
            preview = _text(raw_text, 300)
            raise SceneSimError(f"拆场结果不合法：{e}；前 300 字：{preview}") from e

    def _on_retry(rec: dict[str, Any]) -> None:
        if retry_log is not None:
            retry_log.append({**rec, "stage": "scene_plan"})

    try:
        plan, _attempts = run_node_with_retry(
            "draft", _gen, _validate,
            correction_fn=lambda e, raw, a: _scene_plan_correction(
                e, raw or state["raw"], chars, structure=structure),
            on_retry=_on_retry,
            cancel_check=cancel_check,
        )
        return plan
    except SceneSimCancelled:
        raise
    except SceneSimError:
        raise
    except Exception as e:  # noqa: BLE001 - 统一成 SceneSimError，上游只接一种错
        raise SceneSimError(str(e)) from e


# ---------------------------------------------------------------------------
# 舞台状态
# ---------------------------------------------------------------------------


@dataclass
class SceneState:
    scene: dict[str, Any]
    characters: dict[str, dict[str, Any]]
    pov: str
    memories: dict[str, dict[str, Any]] = field(default_factory=dict)
    chapter_memory: ChapterRunMemory | None = None
    # 阶段X：跨章记忆继承（上一章运行记忆 + 本章已发生，按在场角色合并后的文本块）
    prev_memory: dict[str, str] = field(default_factory=dict)
    # 阶段X：RoundEngine 张力告警（连续不屑沉默等；只告警不改剧情）
    tension_warnings: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    turns_by_actor: dict[str, int] = field(default_factory=dict)
    must_not_say_checked: int = 0
    must_not_say_hits: int = 0
    must_not_say_rewrites: int = 0

    def observe(self, actor: str) -> dict[str, Any]:
        """只返回 actor 能感知到的：公共事件 + 自己的私密字段。"""
        if actor not in self.scene["present"]:
            raise SceneSimError(f"{actor} 不在本场 present 里")
        visible = []
        for e in self.events:
            if e.get("visibility") == "public":
                visible.append(e)
            elif actor in (e.get("perceived_by") or []):
                visible.append(e)
        others = [
            _public_card(self.characters[n])
            for n in self.scene["present"] if n != actor and n in self.characters
        ]
        scene_public = {k: v for k, v in self.scene.items() if k not in {"private_notes", "public_facts"}}
        return {
            "actor": actor,
            "scene": scene_public,
            "events": visible[-8:],
            "memory": self.memories.get(actor) or {},
            "private_notes": (self.scene.get("private_notes") or {}).get(actor, ""),
            "must_not_say": self.scene.get("must_not_say") or [],
            "others": others,
        }

    def apply(self, turn: dict[str, Any]) -> dict[str, Any]:
        """校验并追加一个回合事件到场景状态，返回该事件。"""
        is_pass = bool(turn.get("pass"))
        line = "" if is_pass else _text(turn.get("line"))
        action = "" if is_pass else _text(turn.get("action"))
        if not is_pass and not line and not action:
            raise SceneSimError("回合既没有台词也没有动作")
        actor = _text(turn.get("actor"))
        if actor not in self.scene["present"]:
            raise SceneSimError(f"回合 actor「{actor}」不在场")
        visibility = _text(turn.get("visibility")) or "public"
        if visibility not in ("public", "private"):
            visibility = "public"
        perceived = turn.get("perceived_by")
        if isinstance(perceived, list):
            perceived = [str(x) for x in perceived if str(x) in self.scene["present"]]
        else:
            perceived = list(self.scene["present"]) if visibility == "public" else [actor]
        if actor not in perceived:
            perceived.append(actor)
        event = {
            "seq": len(self.events) + 1,
            "actor": actor,
            "kind": "silence" if is_pass else ("speak" if line else "act"),
            "line": line,
            "action": action,
            "target": _text(turn.get("target")),
            "intent": _text(turn.get("intent")),
            "subtext": _text(turn.get("subtext")),
            "emotion": _text(turn.get("emotion")),
            "advances_goal": False if is_pass else bool(turn.get("advances_goal")),
            "scene_done": bool(turn.get("scene_done")),
            "visibility": visibility,
            "perceived_by": perceived,
        }
        if is_pass:
            # 阶段X：沉默带原因（fear/avoid/contempt/unknown），渲染与张力告警都用它；旧事件无此字段回退原文。
            event["pass_reason"] = _text(turn.get("pass_reason")) or "unknown"
        self.events.append(event)
        self.turns_by_actor[actor] = self.turns_by_actor.get(actor, 0) + 1
        return event

    def turn_count(self) -> int:
        """返回本场已记录的回合数。"""
        return len(self.events)


def pick_next_actor(state: SceneState) -> str:
    """确定性话轮：POV 先开口；被指向的人优先反应；其余按开口次数轮转。"""
    present = list(state.scene["present"])
    if not state.events:
        return state.pov if state.pov in present else present[0]
    last = state.events[-1]
    target = _text(last.get("target"))
    if target in present and target != last.get("actor"):
        # 上一句是冲他说的，先给他一个反应回合；但别让他连续抢话。
        if state.turns_by_actor.get(target, 0) <= state.turns_by_actor.get(last.get("actor"), 0):
            return target
    # 话没说完（逗号/省略号收尾）时，允许同一个人接一句；最多连续 2 回合。
    line = _text(last.get("line"))
    if line.endswith(("，", "…", "——")) and last.get("actor") in present:
        consecutive = 0
        for e in reversed(state.events):
            if e.get("actor") == last.get("actor"):
                consecutive += 1
            else:
                break
        if consecutive < 2:
            return last.get("actor")
    candidates = [n for n in present if n != last.get("actor")] or present
    return min(candidates, key=lambda n: (state.turns_by_actor.get(n, 0), present.index(n)))


# ---------------------------------------------------------------------------
# 角色回合
# ---------------------------------------------------------------------------


def _quote_free(line: str) -> str:
    """模型常把台词自带引号；去掉最外层，正文由 Composer 统一加引号。"""
    s = line.strip()
    pairs = [("“", "”"), ("「", "」"), ("『", "』"), ('"', '"'), ("'", "'")]
    for a, b in pairs:
        if s.startswith(a) and s.endswith(b) and len(s) >= 2:
            s = s[1:-1].strip()
            break
    return re.sub(r"\s*\n\s*", " ", s).strip()


def _voice_flags(card: dict[str, Any]) -> dict[str, Any]:
    return parse_voice_flags(_text(card.get("voice")))


def _voice_guide(card: dict[str, Any]) -> str:
    """给回合一个自然说话区间；不再按句长区间下“每句配额”。

    阶段O：把角色卡里的态度样本附在声纹提示里，让角色 agent 听得见“脾气钩子”，
    而不是只拿到句长/口头禅这类冷规则（只学脾气，不照抄台词）。
    阶段T（2026-12-20）：优先附角色卡的「生计口气」（这人靠什么吃饭、话从哪长），
    让角色 agent 照生计写话，而不只是挑一句“带态度”的贴片。
    """
    voice = _text(card.get("voice"))
    samples = _voice_samples(card)
    m_live = re.search(r"生计口气\s*[「『\"“]([^」』\"”]+)[」』\"”]", voice)
    live_tail = (
        f"；生计口气（只学这话从什么生计里长出来，不照抄原句）：「{m_live.group(1).strip()}」"
        if m_live else ""
    )
    attitude = ""
    for line in samples:
        if re.search(r"[？?！!…]|——|难道|偏偏|怎么|凭什么|罢了|哼", line):
            attitude = line.strip()
            break
    if not attitude and samples:
        attitude = samples[0].strip()
    tail = f"{live_tail}；态度样本（只学这股脾气/反应方式，不照抄原句）：「{attitude}」" if attitude else live_tail
    m = re.search(r"句长中位\s*(\d+)\s*[–\-~至]\s*(\d+)\s*字", voice)
    if m:
        lo, hi = m.group(1), m.group(2)
        return f"2–3 句，合计 30–60 字；至少两句完整话，长短句混用，不要只丢一句电报。你的声纹中位是 {lo}–{hi} 字，但这是事后统计，不是每句都要卡的数字；数字多时拆成 2–3 个短句，一句一个数{tail}。"
    return f"2–3 句，合计 30–60 字；至少两句完整话，长短句混用，像人说话，不要只丢一句电报{tail}。"


def validate_turn_voice(
    actor: str,
    line: str,
    chars: dict[str, dict[str, Any]],
    present: list[str],
) -> list[str]:
    """单回合的硬校验：禁语、别人的口头禅、单句过长。"""
    if not line:
        return []
    errors: list[str] = []
    card = chars.get(actor) or {}
    flags = _voice_flags(card)
    for b in flags.get("banned") or []:
        if b and b in line:
            errors.append(f"命中禁语「{b}」")
    for other in present:
        if other == actor or other not in chars:
            continue
        of = _voice_flags(chars[other])
        for m in of.get("marks") or []:
            if m and len(m) >= 2 and m in line:
                errors.append(f"用了{other}的口头禅「{m}」")
    cap = flags.get("max_len")
    if cap:
        # 声纹上限是“中位倾向”，不是每句配额；单回合只拦真正的失控长句。
        # 27 字的整句在某些角色的声纹卡上也可能是自然口语，交给章级中位检查，
        # 这里只兜底超过 3 倍上限 + 10 字的异常句。
        hard_cap = max(32, int(cap) * 3 + 10)
        for sentence in [x.strip() for x in re.split(r"[。！？；\n]+", line) if x.strip()]:
            if len(sentence) > hard_cap:
                errors.append(f"单句超长（「{sentence}」{len(sentence)}字，声纹上限{cap}字，硬上限{hard_cap}字）")
                break
    return errors


def _norm_scan(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff0-9]", "", str(text or ""))


def must_not_say_hits(text: str, items: list[str]) -> list[str]:
    """确定性命中：把 must_not_say 原文（含引号里的短词）逐条扫台词/动作。"""
    body = _norm_scan(text)
    if not body:
        return []
    hits: list[str] = []
    for raw_item in items or []:
        item = str(raw_item or "")
        candidates = [item]
        candidates.extend(re.findall(r"[「“]([^」”]{4,})[」”]", item))
        for cand in candidates:
            needle = _norm_scan(cand)
            if len(needle) >= 3 and needle in body:
                hits.append(item)
                break
    return hits


def _normalize_turn(raw: Any, actor: str, present: list[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SceneSimError("角色回合不是 JSON 对象")
    is_pass = bool(raw.get("pass"))
    line = "" if is_pass else _quote_free(_text(raw.get("line")))
    action = "" if is_pass else _text(raw.get("action"))
    target = _text(raw.get("target"))
    if target not in present:
        target = ""
    visibility = _text(raw.get("visibility")) or "public"
    if visibility not in ("public", "private"):
        visibility = "public"
    perceived = raw.get("perceived_by")
    if isinstance(perceived, list):
        perceived = [str(x) for x in perceived if str(x) in present]
    else:
        perceived = list(present) if visibility == "public" else [actor]
    return {
        "actor": actor,
        "line": line,
        "action": action,
        "target": target,
        "intent": _text(raw.get("intent")),
        "subtext": _text(raw.get("subtext")),
        "emotion": _text(raw.get("emotion")),
        "advances_goal": False if is_pass else bool(raw.get("advances_goal")),
        "secret_leak": bool(raw.get("secret_leak")),
        "pass": is_pass,
        # 阶段X：不改输出 schema——模型填了合法 pass_reason 就采信，否则从 emotion+subtext 推断。
        "pass_reason": normalize_pass_reason(
            raw.get("pass_reason"), _text(raw.get("emotion")), _text(raw.get("subtext"))
        ) if is_pass else "",
        "scene_done": bool(raw.get("scene_done")),
        "visibility": visibility,
        "perceived_by": perceived,
    }


def _observation_text(state: SceneState, actor: str) -> str:
    obs = state.observe(actor)
    scene = obs["scene"]
    lines = [
        f"地点：{scene.get('location')}",
        f"时间：{scene.get('time')}",
        f"在场：{'、'.join(scene.get('present') or [])}",
        f"本场目标：{scene.get('goal')}",
        f"本场冲突：{scene.get('conflict') or '（未写）'}",
        f"本场转折：{scene.get('turn') or '（未写）'}",
        f"本场结果：{scene.get('result') or '（未写）'}",
    ]
    nums = scene.get("numbers") or {}
    if nums.get("facts"):
        lines.append("本场数字清单（只能用这些原值）：")
        for f in nums["facts"]:
            lines.append(f"  {f.get('key')}: {f.get('value')}")
    if nums.get("forbidden"):
        lines.append("全章禁用值：" + "、".join(_as_list(nums.get("forbidden"))))
    if obs["private_notes"]:
        lines.append(f"只有你知道：{obs['private_notes']}")
    # 记忆只走 prompt 的 {{memory}} 段；这里不再重复一份，避免占 token。
    # public_facts 已从 SceneState.observe 和 scene_character prompt 移除。
    lines.append("你刚才看到/听到：")
    if not obs["events"]:
        lines.append("（本场还没发生事情）")
    else:
        for e in obs["events"]:
            if e.get("kind") == "silence":
                lines.append(f"- {e['actor']}：{silence_text(e.get('pass_reason'))}")
                continue
            bits = [f"{e['actor']}：动作「{e['action']}」"]
            if e.get("line"):
                bits.append(f"台词「{e['line']}」")
            if e.get("intent"):
                bits.append(f"目的「{e['intent']}」")
            lines.append("- " + "；".join(bits))
    return "\n".join(lines)


def _other_marks(actor: str, chars: dict[str, dict[str, Any]], present: list[str]) -> str:
    lines = []
    for n in present:
        if n == actor or n not in chars:
            continue
        ms = _voice_flags(chars[n]).get("marks") or []
        if ms:
            lines.append(f"{n}：{'、'.join(ms)}")
    return "\n".join(lines) or "（无；也不许用别人的标志句）"


def _memory_for_actor(state: SceneState, actor: str) -> str:
    """拼角色本回合的记忆段：优先用跨章合并块（上一章+本章），再补 memory/<角色>.json 的更早章。"""
    prev = (state.prev_memory or {}).get(actor) or ""
    if prev:
        cross = _memory_text(state.memories.get(actor) or {})
        if cross and not cross.startswith("（没有跨章记忆"):
            return prev + "\n\n【更早的章】\n" + cross
        return prev
    return _combined_memory_text(state.memories.get(actor) or {}, state.chapter_memory, actor)


def _voice_turn_correction(actor: str, errors: list[str], chars: dict[str, dict[str, Any]],
                           present: list[str]) -> str:
    """声纹回合不合格定点纠偏：列角色 A 自己的口头禅/禁语 + 你写的 Y 属于角色 B。"""
    card = chars.get(actor) or {}
    flags = _voice_flags(card)
    my_marks = [str(x) for x in (flags.get("marks") or []) if str(x)]
    mine = "、".join(f"「{x}」" for x in my_marks) or "（无）"
    lines: list[str] = []
    for err in errors:
        m = re.search(r"用了(.+?)的口头禅「(.+?)」", err)
        if m:
            other, phrase = m.group(1), m.group(2)
            other_marks = [str(x) for x in (_voice_flags(chars.get(other) or {}).get("marks") or []) if str(x)]
            tail = f"（属于{other}的口头禅" + (f"「{'、'.join(other_marks)}」" if other_marks else "") + "）"
            lines.append(f"{actor} 的口头禅是{mine}，你写了「{phrase}」{tail}；重写本回合，不许用别人的口头禅。")
            continue
        m2 = re.search(r"命中禁语「(.+?)」", err)
        if m2:
            lines.append(f"{actor} 命中自己的禁语「{m2.group(1)}」；重写本回合，不许出现这个词。")
            continue
        if "单句超长" in err:
            lines.append(f"{actor} 上一回合 {err}；拆成 2–3 个短句重写本回合。")
            continue
        lines.append(err)
    return "；".join(lines) if lines else "；".join(errors)


def _note_turn_retry(retry_log: list[dict[str, Any]] | None, actor: str, turn_index: int,
                     attempt: int, error: str) -> None:
    """记一条回合级重试审计（attempt + 失败原因 correction），供上层写 node_runs。"""
    if retry_log is None:
        return
    retry_log.append({
        "node": "draft",
        "stage": f"turn:{actor}#{turn_index}",
        "attempt": attempt,
        "error": str(error or "")[:500],
        "correction": str(error or "")[:1000],
    })


def generate_turn(
    state: SceneState,
    actor: str,
    turn_index: int,
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    retry_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """让一个角色 agent 出**一个结构化回合**；不合格带定点 correction 在同回合内重试。"""
    chat_fn = chat_fn or llm_service._chat
    scene = state.scene
    scene_public = {k: v for k, v in scene.items() if k != "private_notes"}
    card = _char_card(state.characters[actor])
    correction = "（无）"
    last_error = ""
    attempts = 1 + node_retry_limit()
    for _attempt in range(1, attempts + 1):
        prompt = get_prompt("scene_character").render(
            character_name=actor,
            character_card=json.dumps(card, ensure_ascii=False, indent=2),
            scene=json.dumps(scene_public, ensure_ascii=False, indent=2),
            props="；".join(scene.get("props") or []) or "（无）",
            must_hit="；".join(scene.get("must_hit") or []) or "（无）",
            voice_guide=_voice_guide(card),
            observation=_observation_text(state, actor),
            memory=_memory_for_actor(state, actor),
            private_notes=(scene.get("private_notes") or {}).get(actor) or "（无）",
            must_not_say="\n".join(f"- {x}" for x in (scene.get("must_not_say") or [])) or "（无）",
            other_marks=_other_marks(actor, state.characters, scene["present"]),
            relations=scene.get("relations") or "（无关系图谱；不要替角色编关系）",
            turn_index=str(turn_index),
            max_turns=str(scene.get("max_turns") or 5),
            correction=correction,
        )
        r = chat_fn(
            "writer", [{"role": "user", "content": prompt}],
            max_tokens=1400, timeout=180, model=model,
            cancel_check=cancel_check,
        )
        if r.get("cancelled"):
            raise SceneSimCancelled("用户取消（角色回合）")
        if not r.get("ok"):
            last_error = f"{actor} 角色回合模型失败：{r.get('error') or '未知错误'}"
            correction = last_error
            _note_turn_retry(retry_log, actor, turn_index, _attempt, last_error)
            continue
        raw = llm_service.parse_json_loose(llm_service.strip_code_fence(r.get("text") or ""))
        try:
            turn = _normalize_turn(raw, actor, scene["present"])
        except SceneSimError as e:
            last_error = str(e)
            correction = last_error
            _note_turn_retry(retry_log, actor, turn_index, _attempt, last_error)
            continue
        # 沉默回合没有台词/动作，不跑扣留与声纹扫描；但仍记一个 silence 事件。
        if turn["pass"]:
            return turn
        if turn["secret_leak"]:
            last_error = "这一回合把必须扣留的事说破了；重写，不要说出来"
            correction = last_error
            _note_turn_retry(retry_log, actor, turn_index, _attempt, last_error)
            continue
        hits = must_not_say_hits(turn["line"] + "\n" + turn["action"], scene.get("must_not_say") or [])
        state.must_not_say_checked += 1
        if hits:
            # 不靠模型自报 secret_leak：命中 must_not_say 原文就重写。
            state.must_not_say_hits += len(hits)
            state.must_not_say_rewrites += 1
            last_error = f"这一回合命中必须扣留项：{hits[:2]}；重写，不要说出来"
            correction = last_error
            _note_turn_retry(retry_log, actor, turn_index, _attempt, last_error)
            continue
        errors = validate_turn_voice(actor, turn["line"], state.characters, scene["present"])
        if errors:
            last_error = "；".join(errors)
            correction = _voice_turn_correction(actor, errors, state.characters, scene["present"]) or last_error
            _note_turn_retry(retry_log, actor, turn_index, _attempt, correction)
            continue
        return turn
    raise SceneSimError(f"{actor} 第 {turn_index} 回合{attempts}次不合格：{last_error}")


def simulate_scene(
    scene: dict[str, Any],
    characters: dict[str, dict[str, Any]],
    pov: str,
    memories: dict[str, dict[str, Any]] | None = None,
    chapter_memory: ChapterRunMemory | None = None,
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress: Callable[[int, str], None] | None = None,
    prev_memory: dict[str, str] | None = None,
    retry_log: list[dict[str, Any]] | None = None,
) -> SceneState:
    """驱动多回合场景模拟直至完成或达上限，返回状态。"""
    state = SceneState(
        scene=scene, characters=characters, pov=pov,
        memories=memories or {}, chapter_memory=chapter_memory,
        prev_memory=prev_memory or {},
    )
    max_turns = int(scene.get("max_turns") or 5)
    contempt_streak = 0
    for i in range(1, max_turns + 1):
        if cancel_check is not None and cancel_check():
            raise SceneSimCancelled("用户取消（场景回合）")
        actor = pick_next_actor(state)
        turn = generate_turn(
            state, actor, i, model=model, chat_fn=chat_fn, cancel_check=cancel_check,
            retry_log=retry_log,
        )
        state.apply(turn)
        if progress:
            progress(i, f"{scene.get('title')}：{actor} 第 {i}/{max_turns} 回合")
        # 阶段X：连续 2 次不屑沉默（contempt）且本场 result 还没落地 → progress 告警换人逼问。
        # 只告警，不自动改剧情、不改回合走向；max_turns / scene_done 仍是唯一收敛条件。
        if turn.get("pass") and (turn.get("pass_reason") or "unknown") == "contempt":
            contempt_streak += 1
        elif turn.get("pass"):
            contempt_streak = 0
        else:
            contempt_streak = 0
        if contempt_streak >= 2 and not any(e.get("scene_done") for e in state.events):
            warn = (
                f"连续 2 次不屑沉默（{actor}），本场 result 未落地——"
                f"建议 director 换人逼问"
            )
            if warn not in state.tension_warnings:
                state.tension_warnings.append(warn)
                if progress:
                    progress(i, f"{scene.get('title')}｜张力告警：{warn}")
        # 角色只在“本场 result 已经发生”时填 scene_done；max_turns 仍是兜底。
        if turn.get("scene_done"):
            break
    return state


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


def _events_text(scenes: list[SceneState]) -> str:
    out: list[str] = []
    for si, st in enumerate(scenes, 1):
        sc = st.scene
        out.append(
            f"【场景 {si}｜{sc.get('title')}｜{sc.get('location')}｜{sc.get('time')}｜"
            f"在场：{'、'.join(sc.get('present') or [])}】"
        )
        out.append(f"本场目标：{sc.get('goal')}")
        if sc.get("result"):
            out.append(f"本场落点：{sc.get('result')}")
        for e in st.events:
            if e.get("kind") == "silence":
                out.append(f"{e['seq']}. {e['actor']}：{silence_text(e.get('pass_reason'))}")
                continue
            bits = [f"{e['actor']}：动作「{e['action']}」"]
            if e.get("line"):
                bits.append(f"台词「{e['line']}」")
            if e.get("target"):
                bits.append(f"对「{e['target']}」")
            if e.get("intent"):
                bits.append(f"目的「{e['intent']}」")
            if e.get("subtext"):
                bits.append(f"潜台词「{e['subtext']}」")
            if e.get("emotion"):
                bits.append(f"情绪「{e['emotion']}」")
            out.append(f"{e['seq']}. " + "；".join(bits))
        out.append("")
    return "\n".join(out).strip()


def _plan_text(plan: dict[str, Any]) -> str:
    out = [f"POV：{plan.get('pov')}"]
    for i, s in enumerate(plan.get("scenes") or [], 1):
        out.append(
            f"{i}. {s.get('title')}｜{s.get('location')}｜{s.get('time')}｜"
            f"在场：{'、'.join(s.get('present') or [])}｜目标：{s.get('goal')}"
        )
        if s.get("conflict"):
            out.append(f"   本场冲突：{s['conflict']}")
        if s.get("turn"):
            out.append(f"   本场转折：{s['turn']}")
        if s.get("result"):
            out.append(f"   本场结果：{s['result']}")
        if s.get("props"):
            out.append(f"   道具：{'、'.join(s['props'])}")
        if s.get("must_hit"):
            out.append(f"   必须发生：{'；'.join(s['must_hit'])}")
    if plan.get("public_facts"):
        out.append("公开事实：" + "；".join(plan["public_facts"]))
    if plan.get("must_not_say"):
        out.append("必须扣留：" + "；".join(plan["must_not_say"]))
    return "\n".join(out)


def _pick(ctx: dict[str, Any], key: str) -> str:
    for p in ctx.get("parts") or []:
        if key in str(p.get("label") or "") and str(p.get("text") or "").strip():
            return str(p["text"])
    return "（无）"


def _scene_block(scene: dict[str, Any]) -> str:
    """本场场景的结构化文本（不带上层 public_facts / must_not_say / numbers，
    避免把非 POV 可读信息混进叙述规划 prompt）。"""
    def _join(v: Any) -> str:
        if isinstance(v, list):
            return "、".join(str(x) for x in v if str(x).strip())
        return str(v or "").strip()

    lines = [
        f"标题：{_text(scene.get('title')) or '（未命名）'}",
        f"地点：{_text(scene.get('location')) or '（未写）'}",
        f"时间：{_text(scene.get('time')) or '（未写）'}",
        f"在场：{_join(scene.get('present')) or '（未写）'}",
        f"本场目标：{_text(scene.get('goal')) or '（未写）'}",
    ]
    for key, label in (
        ("conflict", "本场冲突"),
        ("turn", "本场转折"),
        ("result", "本场落点"),
        ("props", "道具"),
        ("must_hit", "必须发生"),
    ):
        val = _join(scene.get(key))
        if val:
            lines.append(f"{label}：{val}")
    return "\n".join(lines)


def _narration_events_block(events: Any) -> str:
    """本场 events → 叙述规划可读文本；只给非对白参考的事实边界。"""
    if isinstance(events, str):
        return events.strip() or "（本场无事件）"
    if not isinstance(events, list):
        return "（本场无事件）"
    out: list[str] = []
    for i, e in enumerate(events, 1):
        if not isinstance(e, dict):
            continue
        if e.get("kind") == "silence":
            out.append(f"{i}. {e.get('actor') or '某人'}：沉默，没接话")
            continue
        bits = [f"{e.get('actor') or '某人'}：动作「{e.get('action') or ''}」"]
        if e.get("line"):
            bits.append(f"台词「{e.get('line')}」")
        if e.get("target"):
            bits.append(f"对「{e.get('target')}」")
        if e.get("intent"):
            bits.append(f"目的「{e.get('intent')}」")
        if e.get("subtext"):
            bits.append(f"潜台词「{e.get('subtext')}」")
        if e.get("emotion"):
            bits.append(f"情绪「{e.get('emotion')}」")
        out.append(f"{i}. " + "；".join(bits))
    return "\n".join(out) or "（本场无事件）"


def _parse_narration_beats(raw: Any) -> list[dict[str, Any]] | None:
    """解析叙述规划器输出；只接受 JSON 数组（或 {"beats":[...]}），否则 None 触发降级。"""
    if isinstance(raw, list):
        obj: Any = raw
    elif isinstance(raw, str):
        txt = llm_service.strip_code_fence(raw.strip())
        if not txt:
            return None
        try:
            obj = json.loads(txt)
        except (json.JSONDecodeError, TypeError):
            m = re.search(r"\[[\s\S]*\]", txt)
            if not m:
                return None
            try:
                obj = json.loads(m.group(0))
            except (json.JSONDecodeError, TypeError):
                return None
    elif isinstance(raw, dict):
        obj = raw
    else:
        return None
    if isinstance(obj, dict):
        obj = obj.get("beats") if isinstance(obj.get("beats"), list) else None
    if not isinstance(obj, list):
        return None
    allowed = {"observation", "reasoning", "cost", "transition", "voice", "idle"}
    beats: list[dict[str, Any]] = []
    for item in obj:
        if not isinstance(item, dict):
            continue
        typ = str(item.get("type") or "").strip().lower()
        text = str(item.get("text") or "").strip()
        if typ not in allowed or not text:
            continue
        beat: dict[str, Any] = {"type": typ, "text": text}
        if typ == "reasoning":
            beat["flip"] = bool(item.get("flip"))
        elif item.get("flip") is not None:
            beat["flip"] = bool(item.get("flip"))
        if item.get("cost_to") is not None:
            beat["cost_to"] = str(item.get("cost_to") or "").strip()
        anchors = item.get("anchors")
        if isinstance(anchors, list):
            clean_anchors = [str(a).strip() for a in anchors if str(a).strip()][:3]
            if clean_anchors:
                beat["anchors"] = clean_anchors
        beats.append(beat)
    return beats


def _plan_narration(
    scene: dict[str, Any],
    events: Any,
    ctx: dict[str, Any],
    pov: str = "",
    memory_text: str = "",
    must_not_say: list[str] | None = None,
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    warnings: list[str] | None = None,
    scene_index: int = 1,
) -> list[dict[str, Any]]:
    """叙述规划 pass：为单场生成结构化非对白 beats。

    解析失败/模型失败降级返回 []（不阻断主流程），并在 warnings 记一条。
    """
    def _warn(msg: str) -> None:
        if warnings is not None:
            warnings.append(msg)

    chat_fn = chat_fn or llm_service._chat
    mn = list(must_not_say) if must_not_say is not None else list(scene.get("must_not_say") or [])
    try:
        prompt = get_prompt("scene_narration").render(
            scene=_scene_block(scene),
            events=_narration_events_block(events),
            chapter_card=_pick(ctx, "章纲卡"),
            pov=pov or "（未指定）",
            memory=memory_text or "（无）",
            style_paradigm=_pick(ctx, "风格范式"),
            must_not_say="；".join(str(x) for x in mn if str(x).strip()) or "（无）",
        )
        r = chat_fn(
            "writer", [{"role": "user", "content": prompt}],
            max_tokens=4000, timeout=180, model=model,
            cancel_check=cancel_check,
        )
        if r.get("cancelled"):
            raise SceneSimCancelled("用户取消（叙述规划）")
        if not r.get("ok"):
            _warn(f"场景{scene_index} 叙述规划失败，降级空 beats：{r.get('error') or '未知错误'}")
            return []
        parsed = _parse_narration_beats(r.get("text") or "")
        if parsed is None:
            _warn(f"场景{scene_index} 叙述规划输出不是合法 JSON 数组，降级空 beats")
            return []
        return parsed
    except SceneSimCancelled:
        raise
    except Exception as e:  # noqa: BLE001
        _warn(f"场景{scene_index} 叙述规划异常，降级空 beats：{type(e).__name__}: {e}")
        return []


def _narration_text(narration: list[dict[str, Any]] | None) -> str:
    """把 narration_scenes / beats 渲染成 composer prompt 里的可读骨架。"""
    if not narration:
        return "（本章无叙述规划；按事件日志与第九节非对白规则自由写，仍须遵守观察→推理→代价。）"
    out: list[str] = []
    scenes = narration
    if all(isinstance(x, dict) and isinstance(x.get("beats"), list) for x in narration):
        for si, s in enumerate(scenes, 1):
            title = _text(s.get("title")) or f"场景{si}"
            out.append(f"【场景{si}｜{title}】")
            beats = s.get("beats") or []
            if not beats:
                out.append("- （本场无结构化 beats；按第九节非对白规则自由写）")
                continue
            for b in beats:
                if not isinstance(b, dict):
                    continue
                typ = str(b.get("type") or "").strip().lower() or "observation"
                line = f"- [{typ}] {str(b.get('text') or '').strip()}"
                if typ == "reasoning" and b.get("flip"):
                    line += "（flip=true：先错误安慰→再一想推翻，不许删翻层）"
                if typ == "voice":
                    line += "（voice：主角活气/态度，必须落进正文，不许洗成客观陈述）"
                if typ == "idle":
                    line += "（idle：闲笔/旁人一句人味/环境小意外，不推进事件；可挑一两处落进正文）"
                if b.get("cost_to"):
                    line += f"（cost_to={b.get('cost_to')}）"
                anchors = b.get("anchors")
                if isinstance(anchors, list) and anchors:
                    line += f"（anchors: {'、'.join(str(a) for a in anchors)}）"
                out.append(line)
    else:
        for b in narration:
            if not isinstance(b, dict):
                continue
            typ = str(b.get("type") or "").strip().lower() or "observation"
            line = f"- [{typ}] {str(b.get('text') or '').strip()}"
            if typ == "reasoning" and b.get("flip"):
                line += "（flip=true：先错误安慰→再一想推翻，不许删翻层）"
            if typ == "voice":
                line += "（voice：主角活气/态度，必须落进正文，不许洗成客观陈述）"
            if typ == "idle":
                line += "（idle：闲笔/旁人一句人味/环境小意外，不推进事件；可挑一两处落进正文）"
            if b.get("cost_to"):
                line += f"（cost_to={b.get('cost_to')}）"
            anchors = b.get("anchors")
            if isinstance(anchors, list) and anchors:
                line += f"（anchors: {'、'.join(str(a) for a in anchors)}）"
            out.append(line)
    return "\n".join(out) or "（本章无叙述规划；按事件日志与第九节非对白规则自由写。）"


def compose_chapter(
    plan: dict[str, Any],
    scenes: list[SceneState],
    ctx: dict[str, Any],
    chapter: int,
    instruction: str = "",
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    numbers: dict[str, Any] | None = None,
    narration: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """叙述者把事件日志渲染成正文；不是把四段 agent 文本拼起来。"""
    chat_fn = chat_fn or llm_service._chat
    parts = {str(p.get("label") or ""): str(p.get("text") or "") for p in (ctx.get("parts") or [])}
    hard_rules = llm_service._hard_rules_with_settings(parts)  # noqa: SLF001
    prompt = get_prompt("scene_composer").render(
        chapter_card=_pick(ctx, "章纲卡"),
        scene_plan=_plan_text(plan),
        events=_events_text(scenes),
        voices=_pick(ctx, "声纹"),
        style=_pick(ctx, "文风"),
        style_paradigm=_pick(ctx, "风格范式"),
        hard_rules=hard_rules,
        pov=plan.get("pov") or "（按章纲卡 POV）",
        must_not_say="；".join(plan.get("must_not_say") or []) or "（无）",
        public_facts="；".join(plan.get("public_facts") or []) or "（无）",
        clock=_pick(ctx, "时间线"),
        numbers=_numbers_text(numbers or {}),
        chapter_number=str(chapter),
        instruction=instruction or "（无额外要求）",
        narration_beats=_narration_text(narration),
    )
    r = chat_fn(
        "writer", [{"role": "user", "content": prompt}],
        max_tokens=16000, timeout=360, model=model,
        cancel_check=cancel_check,
    )
    if r.get("cancelled"):
        raise SceneSimCancelled("用户取消（合成正文）")
    if not r.get("ok"):
        raise SceneSimError(f"合成正文模型失败：{r.get('error') or '未知错误'}")
    text = llm_service.strip_code_fence((r.get("text") or "").strip())
    if not text:
        raise SceneSimError("合成正文返回空文本")
    text = _compress_if_over(text, chapter, model, chat_fn, cancel_check)
    # 阶段Q：只算对白告警差额，不往正文插句（旧版代码级保底已撤）
    text, shortfall = _ensure_dialogue_floor(text, scenes)
    return {
        "ok": True,
        "text": text,
        "dialogue_shortfall": shortfall,
        "dialogue_floor_warning": (
            f"对白汉字不足 900（差 {shortfall} 个），仅供返修参考，未自动补句" if shortfall > 0 else ""
        ),
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
    }


# ---------------------------------------------------------------------------
# 落盘 / 入口
# ---------------------------------------------------------------------------




def _progress(hooks: Any, pct: int, note: str) -> None:
    if hooks is not None:
        try:
            hooks.progress("draft", pct, note)
        except Exception:
            pass


def _cancel_check(hooks: Any) -> Callable[[], bool] | None:
    if hooks is None:
        return None
    return hooks.cancelled


def _scene_rel(chapter: int, suffix: str) -> str:
    return f"drafts/scene_第{int(chapter):02d}章_{suffix}.json"


def _card_signature(root: Path, chapter: int) -> str:
    """章纲卡+beat sidecar 的指纹；卡一改，旧 scene plan 必须作废重拆。"""
    parts: list[str] = []
    for rel in (
        f"outlines/02_章纲卡/第{int(chapter):02d}章.md",
        f"outlines/02_章纲卡/第{int(chapter):02d}章.beats.json",
        # 2026-12-11 动态大纲（官方三级大纲页 L160-162）：
        # 上游卷纲/卷弧一改，下游 scene plan 必须作废重拆。
        "outlines/01_大纲与规划/卷纲_第1卷.md",
        "outlines/01_大纲与规划/卷弧_第1卷.md",
    ):
        p = root / rel
        parts.append(p.read_text(encoding="utf-8") if p.is_file() else "")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _plan_matches_card(plan: dict[str, Any], root: Path, chapter: int) -> bool:
    return str(plan.get("card_sig") or "") == _card_signature(root, chapter)


def run_scene_sim(
    ctx: dict[str, Any],
    root: Path,
    chapter: int,
    instruction: str = "",
    model: str = "",
    hooks: Any = None,
    chat_fn: ChatFn | None = None,
    plan: dict[str, Any] | None = None,
    save: bool = True,
    structure: Any = "full",
) -> dict[str, Any]:
    """场景模拟主入口。返回 {ok,text,...}，由现有生成链路落草稿/质检/机检。

    阶段AI：structure=minimal 走极简拆场（固定 1 场 / ≤2 人 / 无全章 24 回合补回合）；默认 full 零改动。
    """
    from server.services.structure_mode import is_minimal, normalize_structure

    structure = normalize_structure(structure)
    minimal = is_minimal(structure)
    node_retries: list[dict[str, Any]] = []
    try:
        chars = load_characters(root)
        numbers = load_numbers(root)
        memories = load_character_memories(root, chars)
        world_relations = load_world_relations(root)
        # 阶段X：上一章运行记忆（跨章记忆继承） + 动态关系状态（关系变化回写）。
        prev_ch_mem = load_prev_chapter_memory(root, chapter)
        relation_state = load_relationship_state(root)
        chat_fn = chat_fn or llm_service._chat
        cancel_check = _cancel_check(hooks)
        plan_path = safe_join(root, _scene_rel(chapter, "plan"))
        events_path = safe_join(root, _scene_rel(chapter, "events"))
        memory_path = safe_join(root, _scene_rel(chapter, "memory"))
        narration_path = safe_join(root, _scene_rel(chapter, "narration"))

        source = "provided"
        card_sig = _card_signature(root, chapter)
        if plan is None and plan_path.is_file():
            try:
                plan = json.loads(_read(plan_path))
                if not _plan_matches_card(plan, root, chapter):
                    # 旧 plan 对应旧章纲卡，重跑会把旧事件再演一遍；必须作废。
                    plan = None
                    source = "stale_card"
                else:
                    source = "file"
            except json.JSONDecodeError:
                plan = None
        if plan is None:
            _progress(hooks, 32, "拆场景…")
            plan = build_scene_plan(
                ctx, chapter, chars, instruction=instruction, model=model,
                chat_fn=chat_fn, cancel_check=cancel_check, numbers=numbers,
                relations=relations_text(world_relations, 10),
                retry_log=node_retries,
                structure=structure,
            )
            source = "llm" if source != "stale_card" else "llm_stale_card"
        plan = _normalize_plan(plan, chars, chapter, structure=structure)
        # 阶段AH：拆场回合数告警（P2「拆场·回合过少」：单场 <4 已夹紧 / 全章 <24 已补回合），随结果回传并落 plan.json。
        plan_warnings: list[dict[str, Any]] = list(plan.get("plan_warnings") or [])
        if plan_warnings:
            _progress(hooks, 33, "拆场告警（回合过少）：" + "；".join(
                str(w.get("detail"))[:60] for w in plan_warnings[:3]))
        # 阶段V（V3）：场景计划在场人闭集 —— conflict/turn/result/must_hit 出现「住户/邻居/那人/有人」
        # 这类称谓式他人 → P2 告警（不阻断），随 scene_sim 结果回传，gate 也会再查一遍。
        plan_presence_issues: list[dict[str, Any]] = []
        try:
            from server.services import narrative_quality_service as _nq
            plan_presence_issues = (_nq.run_plan_presence_check(plan, list(chars), chapter)
                                    .get("result") or [])
            if plan_presence_issues:
                _progress(hooks, 33, "拆场告警（在场人闭集）：" + "；".join(
                    f"[{i.get('level')}] {i.get('kind')}：{str(i.get('detail'))[:40]}"
                    for i in plan_presence_issues[:3]))
        except Exception:  # noqa: BLE001  告警失败不阻断拆场
            plan_presence_issues = []
        # 全局扣留项必须下发到每一场；否则角色 agent 只看到本场空数组，
        # 会在对白里把“抚恤/病故/赵包头”这类后文信息提前说破。
        global_must = list(plan.get("must_not_say") or [])
        for scene in plan["scenes"]:
            merged = list(dict.fromkeys(global_must + list(scene.get("must_not_say") or [])))
            scene["must_not_say"] = merged
            scene["numbers"] = numbers
            # 2026-12-11 升级：一跳局部关系 + 2 跳邻域（MiroFish GraphRAG 层的本地替代）。
            # 一跳保住原有口径；多跳只补"在场人通过一层中间人连到谁"，带 hop/path 可回溯。
            # must_not_say 仍逐场下发——多跳关系只是压力，不是可说破的事实。
            try:
                from server.services.relation_graph import (
                    relation_neighborhood, neighborhood_text,
                )
                present = [str(n) for n in (scene.get("present") or []) if str(n)]
                nb = relation_neighborhood(
                    world_relations, present,
                    hay=" ".join(str(scene.get(k) or "")
                                 for k in ("title", "location", "goal", "conflict")),
                    max_hops=2, max_edges=12,
                )
                far = [e for e in (nb.get("edges") or []) if int(e.get("hops") or 0) >= 2]
                local_txt = relations_text(
                    relations_for_scene(world_relations, scene, chars), limit=6,
                )
                if far:
                    scene["relations"] = (local_txt + "\n**间接压力（2跳，仅供判断，不许说破）**\n"
                                          + neighborhood_text({"edges": far}, limit=4))
                else:
                    scene["relations"] = local_txt
            except Exception:  # noqa: BLE001  多跳失败退回一跳，不阻断
                scene["relations"] = relations_text(
                    relations_for_scene(world_relations, scene, chars), limit=6,
                )
            # 阶段X · X2：静态图谱 + 动态关系变化（只注入本场在场人相关条目，must_not_say 优先）。
            try:
                dyn_rel = state_relations_text(
                    relation_state,
                    [str(n) for n in (scene.get("present") or []) if str(n)],
                    must_not_say=list(scene.get("must_not_say") or []),
                )
            except Exception:  # noqa: BLE001  动态关系失败不阻断
                dyn_rel = ""
            if dyn_rel:
                base_rel = scene.get("relations") or ""
                scene["relations"] = (
                    (base_rel + "\n" if base_rel else "")
                    + "**近章关系变化（只用于态度，不许说破）**\n" + dyn_rel
                ).strip()
        if save:
            _write_json_verified(plan_path, {**plan, "source": source,
                                              "card_sig": card_sig,
                                              "created_at": datetime.now().isoformat()})

        run_memory = ChapterRunMemory(chapter=chapter, pov=plan["pov"])
        states: list[SceneState] = []
        narration_warnings: list[str] = []
        narration_scenes: list[dict[str, Any]] = []
        narration_beats: list[dict[str, Any]] = []
        total = len(plan["scenes"])
        for si, scene in enumerate(plan["scenes"], 1):
            if cancel_check is not None and cancel_check():
                raise SceneSimCancelled("用户取消（下一场前）")
            _progress(hooks, 36 + int(42 * (si - 1) / max(1, total)),
                      f"场景 {si}/{total}：{scene.get('title')}")
            # 阶段X · X1：本场在场角色的记忆块 = 上一章运行记忆 + 本章已发生（不在场的角色不给）。
            try:
                prev_ctx = merge_into_context(
                    prev_ch_mem, run_memory,
                    [str(n) for n in (scene.get("present") or []) if str(n)],
                    must_not_say=list(scene.get("must_not_say") or []),
                )
            except Exception:  # noqa: BLE001  记忆继承失败退回原记忆路径，不阻断
                prev_ctx = {}
            st = simulate_scene(
                scene, chars, plan["pov"], memories=memories,
                chapter_memory=run_memory, model=model, chat_fn=chat_fn,
                cancel_check=cancel_check, prev_memory=prev_ctx,
                retry_log=node_retries,
                progress=lambda i, note, _si=si: _progress(
                    hooks, 36 + int(42 * ((_si - 1) + i / max(1, int(scene.get("max_turns") or 5))) / max(1, total)),
                    note,
                ),
            )
            run_memory.add_scene(scene, st.events)
            states.append(st)
            # 2026-12-19 阶段12：非对白叙述规划 pass（与对话 events 层对称）。
            # 解析失败/模型失败降级空 beats，不阻断主流程；save=False 时不落盘。
            _progress(hooks, 80, f"场景 {si}/{total}：叙述规划…")
            try:
                nb = _plan_narration(
                    scene, st.events, ctx,
                    pov=plan["pov"],
                    memory_text=_combined_memory_text(
                        memories.get(plan["pov"]), run_memory, plan["pov"],
                    ),
                    must_not_say=list(scene.get("must_not_say") or plan.get("must_not_say") or []),
                    model=model, chat_fn=chat_fn, cancel_check=cancel_check,
                    warnings=narration_warnings, scene_index=si,
                )
            except SceneSimCancelled:
                raise
            except Exception as e:  # noqa: BLE001
                narration_warnings.append(f"场景{si} 叙述规划异常，降级空 beats：{type(e).__name__}: {e}")
                nb = []
            narration_scenes.append({
                "scene_index": si,
                "title": _text(scene.get("title")) or f"场景{si}",
                "location": _text(scene.get("location")),
                "beats": nb,
            })
            narration_beats.extend(nb)

        memory_doc = run_memory.as_doc()
        if save:
            _write_json_verified(memory_path, memory_doc)

        # 阶段X · X2：本章结束把事件里的关系变化追加进 canon/relationship_state.json（同章幂等）。
        try:
            rel_write = write_relationship_changes(
                root, int(chapter),
                [{**s.scene, "events": s.events} for s in states],
                save=save,
            )
        except Exception as e:  # noqa: BLE001  关系回写失败不阻断主流程
            rel_write = {"ok": False, "changes": [], "error": str(e)[:120]}
        tension_warnings = [w for s in states for w in s.tension_warnings]

        events_doc = {
            "chapter": int(chapter),
            "pov": plan["pov"],
            "plan_path": _scene_rel(chapter, "plan").replace("\\", "/"),
            "memory_path": _scene_rel(chapter, "memory").replace("\\", "/"),
            "prev_memory_chapter": int(prev_ch_mem.get("chapter") or 0) if prev_ch_mem else 0,
            "relationship_changes": rel_write.get("changes") or [],
            "tension_warnings": tension_warnings,
            "scene_count": len(states),
            "event_count": sum(len(s.events) for s in states),
            "must_not_say_checked": sum(s.must_not_say_checked for s in states),
            "must_not_say_hits": sum(s.must_not_say_hits for s in states),
            "must_not_say_rewrites": sum(s.must_not_say_rewrites for s in states),
            "created_at": datetime.now().isoformat(),
            "run_memory": memory_doc,
            "scenes": [
                {
                    **s.scene,
                    "events": s.events,
                }
                for s in states
            ],
        }
        if save:
            _write_json_verified(events_path, events_doc)

        narration_doc = {
            "chapter": int(chapter),
            "pov": plan["pov"],
            "plan_path": _scene_rel(chapter, "plan").replace("\\", "/"),
            "events_path": _scene_rel(chapter, "events").replace("\\", "/"),
            "scene_count": len(narration_scenes),
            "beat_count": len(narration_beats),
            "warnings": narration_warnings,
            "created_at": datetime.now().isoformat(),
            "scenes": narration_scenes,
        }
        if save:
            _write_json_verified(narration_path, narration_doc)

        # 2026-12-11：新实体回写（对标官方知识图谱「补进设定」）。
        # 只写 canon/待确认实体.json，不自动建正式卡；人审后才提升。
        # 章节档案回写（官方故事档案页）：本章发生了什么 + 角色当前状态（写到上一章为止）
        try:
            from server.services.chapter_archive import save_chapter_archive
            arch = save_chapter_archive(root, int(chapter))
            if arch.get("ok"):
                _progress(hooks, 97,
                    f"本章档案已落：{arch.get('beats')} 场 / {arch.get('characters')} 角色状态")
        except Exception as e:  # noqa: BLE001
            arch = {"ok": False, "error": str(e)[:120]}

        # 2026-12-11：数值总账 / 时间线随章回写（官方故事档案页 L87-88）。
        # 只记正文有依据的变化；推不出的进 pending 不凑结余；同章重跑幂等；失败不影响主流程。
        try:
            from server.services.chapter_archive import sync_ledger, sync_timeline
            lg = sync_ledger(root, int(chapter))
            tl = sync_timeline(root, int(chapter))
            notes = []
            if lg.get("ok"):
                notes.append(f"总账 +{lg.get('moves', 0)} 笔 / 待确认 {lg.get('pending', 0)}")
            else:
                notes.append(f"总账未回写（{str(lg.get('error'))[:40]}）")
            if tl.get("ok"):
                notes.append(f"时间线「{tl.get('mark') or '未写'}」{tl.get('evidence', '')}")
            else:
                notes.append(f"时间线未回写（{str(tl.get('error'))[:40]}）")
            _progress(hooks, 97, "档案回写：" + "；".join(notes))
        except Exception as e:  # noqa: BLE001
            lg = {"ok": False, "error": str(e)[:120]}
            tl = {"ok": False, "error": str(e)[:120]}

        try:
            from server.services.entity_promotion import promote_to_pending
            promo = promote_to_pending(root, int(chapter))
            if promo.get("ok"):
                _progress(hooks, 97,
                    f"新实体待确认 {promo.get('added', 0)} 条（角色/地点/物品，均需人审）")
        except Exception as e:  # noqa: BLE001
            promo = {"ok": False, "error": str(e)[:120]}

        _progress(hooks, 82, "合成正文（叙述者）…")
        comp = compose_chapter(
            plan, states, ctx, chapter, instruction=instruction, model=model,
            chat_fn=chat_fn, cancel_check=cancel_check, numbers=numbers,
            narration=narration_scenes,
        )
        _progress(hooks, 92, "场景模拟完成，准备质检")

        sim_meta = {
            "source": source,
            "plan_path": _scene_rel(chapter, "plan").replace("\\", "/"),
            "events_path": _scene_rel(chapter, "events").replace("\\", "/"),
            "run_memory_path": _scene_rel(chapter, "memory").replace("\\", "/"),
            "scene_count": len(states),
            "turn_count": events_doc["event_count"],
            "must_not_say_checked": events_doc["must_not_say_checked"],
            "must_not_say_hits": events_doc["must_not_say_hits"],
            "must_not_say_rewrites": events_doc["must_not_say_rewrites"],
            "pov": plan["pov"],
            "plan_presence_issues": plan_presence_issues,
            "plan_warnings": plan_warnings,
            "prev_memory_chapter": events_doc["prev_memory_chapter"],
            "relationship_changes": events_doc["relationship_changes"],
            "tension_warnings": tension_warnings,
        }
        if minimal:
            # 阶段AI：极简模式标记只出现在 minimal 分支，默认 full 的 sim_meta 键与原来逐字一致。
            sim_meta["structure"] = structure
        result = {
            **comp,
            "scene_sim": sim_meta,
            "plan": plan,
            "scenes": [
                {"scene": s.scene, "events": s.events} for s in states
            ],
        }
        if node_retries:
            sim_meta["node_retries"] = list(node_retries)
            result["node_retries"] = list(node_retries)
        return result
    except SceneSimCancelled as e:
        out = {"ok": False, "cancelled": True, "error": str(e)}
        if node_retries:
            out["node_retries"] = list(node_retries)
        return out
    except SceneSimError as e:
        out = {"ok": False, "error": str(e)}
        if node_retries:
            out["node_retries"] = list(node_retries)
        return out
    except Exception as e:  # noqa: BLE001
        # 不把未预期异常吞成“成功”；返回可读错误，让上层保留草稿/任务轨迹。
        out = {"ok": False, "error": f"场景模拟异常：{type(e).__name__}: {e}"}
        if node_retries:
            out["node_retries"] = list(node_retries)
        return out
