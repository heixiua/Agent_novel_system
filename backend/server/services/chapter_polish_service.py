"""章后精修 pass（B 方案）：把 scene_sim 结构稿交给单写手补爽感语感。

只改表达、不改事实：输入结构稿 + events 事实边界 + 口气样本，输出精修稿；
任何失败/空返回都回退原稿，不阻断主生成链。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable


def _clean(v: Any, limit: int = 0) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s[:limit] if limit else s


def _read_events_file(root: Path, rel: str) -> list[dict[str, Any]]:
    """读 events_path 指向的 JSON（gen 没带内存 scenes 时的兜底）。"""
    try:
        from lib.path_safety import safe_join

        p = safe_join(Path(root), rel)
    except Exception:
        p = Path(root) / rel
    if not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(doc, list):
        return [x for x in doc if isinstance(x, dict)]
    if isinstance(doc, dict) and isinstance(doc.get("scenes"), list):
        return [x for x in doc["scenes"] if isinstance(x, dict)]
    return []


def _extract_scenes(gen_or_scenes: Any, root: Path | None = None) -> list[dict[str, Any]]:
    if isinstance(gen_or_scenes, list):
        return [x for x in gen_or_scenes if isinstance(x, dict)]
    if not isinstance(gen_or_scenes, dict):
        return []
    scenes = gen_or_scenes.get("scenes")
    if isinstance(scenes, list) and scenes:
        return [x for x in scenes if isinstance(x, dict)]
    rel = ""
    meta = gen_or_scenes.get("scene_sim")
    if isinstance(meta, dict):
        rel = _clean(meta.get("events_path"))
    if not rel:
        rel = _clean(gen_or_scenes.get("events_path"))
    if rel and root is not None:
        return _read_events_file(Path(root), rel)
    return []


def _scene_meta_and_events(item: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    inner = item.get("scene")
    if isinstance(inner, dict):
        meta = dict(inner)
        events = item.get("events") or inner.get("events") or []
    else:
        meta = dict(item)
        events = item.get("events") or []
    return meta, [e for e in events if isinstance(e, dict)] if isinstance(events, list) else []


def build_facts_boundary(gen_or_scenes: Any, root: Path | None = None, max_chars: int = 20000) -> str:
    """把 scene_sim 的 events 事实日志扁平化成一段文本，供精修写手对照。

    优先用内存里的 gen["scenes"]（刚生成的事实，最新）；缺失时读
    gen["scene_sim"]["events_path"] 指向的 events JSON。只提取事实字段：
    场次/人物/台词/动作/道具/硬动作/落点，不把意图、潜台词当成必须照搬的正文。
    """
    scenes = _extract_scenes(gen_or_scenes, root)
    if not scenes:
        return "（无事实边界数据；只改表达，不新增任何事实、数字、人物、道具）"
    lines: list[str] = []
    for idx, item in enumerate(scenes, 1):
        meta, events = _scene_meta_and_events(item)
        title = _clean(meta.get("title")) or f"场景{idx}"
        loc = _clean(meta.get("location")) or "未注明"
        tm = _clean(meta.get("time")) or "未注明"
        present = meta.get("present")
        if isinstance(present, list):
            present_txt = "、".join(_clean(x) for x in present if _clean(x))
        else:
            present_txt = _clean(present)
        lines.append(f"【场景{idx}：{title}｜地点：{loc}｜时间：{tm}｜在场：{present_txt or '未注明'}】")
        extras: list[str] = []
        props = meta.get("props")
        if isinstance(props, list):
            ptxt = "、".join(_clean(x) for x in props if _clean(x))
            if ptxt:
                extras.append(f"道具：{ptxt}")
        must_hit = meta.get("must_hit")
        if isinstance(must_hit, list):
            mtxt = "；".join(_clean(x) for x in must_hit if _clean(x))
            if mtxt:
                extras.append(f"硬动作：{mtxt}")
        result = _clean(meta.get("result"))
        if result:
            extras.append(f"场落点：{result}")
        if extras:
            lines.append("  " + "；".join(extras))
        if not events:
            lines.append("  （本场无 events 记录；按结构稿原文，不新增事实）")
            continue
        for seq, ev in enumerate(events, 1):
            actor = _clean(ev.get("actor")) or "未署名"
            target = _clean(ev.get("target"))
            kind = _clean(ev.get("kind"))
            line = _clean(ev.get("line"))
            action = _clean(ev.get("action"))
            visibility = _clean(ev.get("visibility"))
            head = f"- {ev.get('seq') or seq}. {actor}"
            if target:
                head += f"→{target}"
            if visibility == "private":
                head += "（私下）"
            body: list[str] = []
            if line:
                body.append(f"台词：「{line}」")
            if action:
                body.append(f"动作：{action}")
            if not body and kind:
                body.append(kind)
            if body:
                lines.append(f"{head}：" + "；".join(body))
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…（事实边界已截断，超出部分按结构稿原样保留）"
    return text


def build_voice_samples_text(root: Path | None = None, ctx: dict[str, Any] | None = None) -> str:
    """取角色卡里的 voice_samples（正面口气例句）；没有则回退到声纹规则。"""
    if root is not None:
        p = Path(root) / "canon" / "characters.json"
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                entries = data.get("characters") if isinstance(data, dict) else data
                blocks: list[str] = []
                for c in entries or []:
                    if not isinstance(c, dict):
                        continue
                    name = _clean(c.get("id") or c.get("name"))
                    raw = c.get("voice_samples")
                    if not name or not isinstance(raw, list):
                        continue
                    samples = [_clean(x) for x in raw if _clean(x)]
                    if samples:
                        blocks.append(name + "：\n" + "\n".join(f"- {s}" for s in samples))
                if blocks:
                    return "\n\n".join(blocks)
            except (OSError, json.JSONDecodeError):
                pass
    for part in (ctx or {}).get("parts") or []:
        label = str(part.get("label") or "")
        txt = str(part.get("text") or "").strip()
        if txt and any(k in label for k in ("口气样本", "voice_samples", "角色样本")):
            return txt
    # 最后兜底：把出场人物声纹当参考，避免 prompt 变量缺失
    for part in (ctx or {}).get("parts") or []:
        label = str(part.get("label") or "")
        txt = str(part.get("text") or "").strip()
        if txt and "声纹" in label:
            return "（无口气例句；按下列声纹写）\n" + txt
    return "（无口气样本；按人物身份与句长写对白）"


def polish_chapter_impl(
    ctx: dict,
    draft_text: str,
    facts_boundary: str,
    model: str = "",
    *,
    root: Path | None = None,
    instruction: str = "",
    cancel_check: Callable[[], bool] | None = None,
    chat_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """调用 chapter_polish prompt 精修结构稿；失败/空返回回退原稿。"""
    from server.prompting.registry import get_prompt
    from server.services.llm.json_repair import strip_code_fence

    draft = str(draft_text or "")
    if not draft.strip():
        return {"ok": False, "text": draft, "model": model, "error": "原稿为空"}
    if chat_fn is None:
        return {"ok": False, "text": draft, "model": model, "error": "缺少 chat 通道"}

    parts = {str(p.get("label") or ""): str(p.get("text") or "") for p in (ctx or {}).get("parts", [])}

    def pick(*keys: str) -> str:
        """按关键字取首个非空分段文本，缺省返回（无）。"""
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    try:
        prompt = get_prompt("chapter_polish").render(
            chapter_card=pick("章纲卡"),
            facts_boundary=str(facts_boundary or "").strip()
            or "（无事实边界数据；只改表达，不新增任何事实、数字、人物、道具）",
            voice_samples=build_voice_samples_text(root, ctx),
            instruction=str(instruction or "").strip() or "（无额外要求）",
            draft_text=draft[:32000],
        )
    except Exception as e:  # noqa: BLE001  # prompt 渲染失败也必须回退原稿，不阻断主链
        return {"ok": False, "text": draft, "model": model,
                "error": f"精修 prompt 渲染失败：{type(e).__name__}: {e}"}
    try:
        r = chat_fn(
            "writer",
            [{"role": "user", "content": prompt}],
            max_tokens=16000,
            timeout=360,
            model=model,
            cancel_check=cancel_check,
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "text": draft, "model": model,
                "error": f"精修调用异常：{type(e).__name__}: {e}"}
    if r.get("cancelled"):
        return {"ok": False, "text": draft, "model": r.get("model") or model,
                "cancelled": True, "error": "用户取消"}
    if not r.get("ok"):
        return {"ok": False, "text": draft, "model": r.get("model") or model,
                "error": r.get("error") or "精修失败"}
    text = strip_code_fence(str(r.get("text") or "").strip())
    text = text.replace("\ufeff", "").strip()
    # 只有空代码围栏（```\n```）也算空返回，必须回退原稿
    if re.fullmatch(r"```[a-zA-Z]*\s*```", text):
        text = ""
    if not text:
        return {"ok": False, "text": draft, "model": r.get("model") or model,
                "error": "精修返回空文本"}
    return {
        "ok": True,
        "text": text,
        "model": r.get("model") or model,
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        "error": "",
    }