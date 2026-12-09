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

_ENGINE = str(settings.engine_path)
if _ENGINE not in sys.path:
    sys.path.insert(0, _ENGINE)

from gates.checks.character_voice_check import parse_voice_flags  # noqa: E402

ChatFn = Callable[..., dict[str, Any]]


class SceneSimError(RuntimeError):
    """场景模拟的可读失败（不是程序崩溃）。"""


class SceneSimCancelled(SceneSimError):
    """用户取消。"""


# ---------------------------------------------------------------------------
# 数据读取
# ---------------------------------------------------------------------------


def _read(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _text(v: Any, limit: int = 0) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s[:limit] if limit else s


def _as_list(v: Any, limit: int = 0) -> list[str]:
    if isinstance(v, list):
        out = [_text(x) for x in v if _text(x)]
    elif v:
        out = [_text(v)]
    else:
        out = []
    return out[:limit] if limit else out


def load_characters(root: Path) -> dict[str, dict[str, Any]]:
    """读 canon/characters.json，按 id/name 建索引。"""
    p = root / "canon" / "characters.json"
    if not p.is_file():
        raise SceneSimError("canon/characters.json 不存在，场景模拟没有角色卡")
    try:
        data = json.loads(_read(p))
    except json.JSONDecodeError as e:
        raise SceneSimError(f"canon/characters.json 不是合法 JSON：{e}") from e
    entries = data.get("characters") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise SceneSimError("canon/characters.json 里没有 characters 数组")
    chars: dict[str, dict[str, Any]] = {}
    for c in entries:
        if not isinstance(c, dict):
            continue
        name = _text(c.get("id") or c.get("name"))
        if not name:
            continue
        chars[name] = c
    if not chars:
        raise SceneSimError("canon/characters.json 里没有可用角色")
    return chars


def load_numbers(root: Path) -> dict[str, Any]:
    """读 canon/numbers.json；没有就返回空，不阻断老书。"""
    p = root / "canon" / "numbers.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(_read(p))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    facts = [f for f in (data.get("facts") or []) if isinstance(f, dict)]
    forbidden = _as_list(data.get("forbidden"))
    return {"facts": facts, "forbidden": forbidden}


def _numbers_text(numbers: dict[str, Any]) -> str:
    facts = numbers.get("facts") or []
    if not facts:
        return "（无数字清单）"
    rows = []
    for f in facts:
        rows.append(f"- {f.get('key')}: {f.get('value')}（可用说法：{'、'.join(_as_list(f.get('aliases')))}）")
    if numbers.get("forbidden"):
        rows.append("- 全章禁用值：" + "、".join(_as_list(numbers.get("forbidden"))))
    return "\n".join(rows)


def load_world_relations(root: Path) -> list[dict[str, Any]]:
    """读 canon/世界观图谱.json 的 relations；只取边，不整图塞进 prompt。"""
    p = root / "canon" / "世界观图谱.json"
    if not p.is_file():
        return []
    try:
        data = json.loads(_read(p))
    except json.JSONDecodeError:
        return []
    relations = data.get("relations") if isinstance(data, dict) else None
    if not isinstance(relations, list):
        return []
    return [r for r in relations if isinstance(r, dict) and r.get("source") and r.get("target")]


def relations_text(relations: list[dict[str, Any]], limit: int = 6) -> str:
    rows: list[str] = []
    for r in relations[:limit]:
        src = _text(r.get("source"))
        target = _text(r.get("target"))
        rel = _text(r.get("relation")) or "相关"
        tension = _text(r.get("tension"))
        if tension:
            rows.append(f"- {src} —{rel}→ {target}：{tension}")
        else:
            rows.append(f"- {src} —{rel}→ {target}")
    return "\n".join(rows) or "（无关系图谱；不要替角色编关系）"


def relations_for_scene(
    relations: list[dict[str, Any]],
    scene: dict[str, Any],
    chars: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """按在场人物/地点取局部关系；不是整张图谱。"""
    present = [str(n) for n in (scene.get("present") or []) if str(n)]
    hay = " ".join(
        str(scene.get(k) or "")
        for k in ("title", "location", "goal", "conflict", "turn", "result")
    ) + " " + " ".join(present)
    matched: list[dict[str, Any]] = []
    for r in relations:
        src = str(r.get("source") or "")
        target = str(r.get("target") or "")
        endpoints = (src, target)
        if any(ep and (ep in hay or any(name in ep for name in present)) for ep in endpoints):
            matched.append(r)
            continue
        for name in present:
            # 角色描述里常提到别人（周砚的描述就提到胡师爷），不能拿描述去扩大关系；
            # 只用职位/身份做弱关联，真正的局部关系由地点和在场人名命中。
            blob = str((chars.get(name) or {}).get("role") or "")
            if any(ep and ep in blob for ep in endpoints):
                matched.append(r)
                break
    # 去重，避免同一关系因多个人名重复注入。
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for r in matched:
        key = (str(r.get("source")), str(r.get("target")), str(r.get("relation")))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out[:8]



def _memory_name(name: str) -> str:
    """角色名做文件名；避免斜杠/冒号把路径带出 memory/。"""
    return re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", name).strip("_") or "character"


def _memory_path(root: Path, name: str) -> Path:
    return safe_join(root, "memory", f"{_memory_name(name)}.json")


def load_character_memories(root: Path, chars: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """读角色自己的跨章记忆；没有就空，不拿作者档案冒充角色记忆。"""
    out: dict[str, dict[str, Any]] = {}
    for name in chars:
        p = _memory_path(root, name)
        if not p.is_file():
            continue
        try:
            data = json.loads(_read(p))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            out[name] = data
    return out


def _memory_text(mem: dict[str, Any]) -> str:
    """角色记忆渲染成短块；只给本人，不拼别人记忆。"""
    chapters = mem.get("chapters") if isinstance(mem.get("chapters"), list) else []
    if not chapters:
        return "（没有跨章记忆；你只知道本场看到的、听到的和角色卡）"
    chapters = sorted(
        [c for c in chapters if isinstance(c, dict)],
        key=lambda c: int(c.get("chapter") or 0),
    )
    lines: list[str] = []
    for ch in chapters[-3:]:
        head = f"第{ch.get('chapter')}章"
        if ch.get("title"):
            head += f"｜{ch.get('title')}"
        lines.append(head)
        for key, label in (
            ("knows", "你知道"), ("saw", "你看见"), ("heard", "你听见"),
            ("told_by", "别人对你说"), ("said", "你说过"), ("promised", "你答应过"),
            ("secret", "只有你知道"), ("unresolved", "还没解决"),
        ):
            vals = [str(x).strip() for x in (ch.get(key) or []) if str(x).strip()]
            if vals:
                lines.append(f"- {label}：" + "；".join(vals[:6]))
    text = "\n".join(lines).strip()
    return text[:1200]


_PROMISE_MARKERS = (
    "答应", "记着", "许你", "给你", "三日", "五日", "明日", "后日",
    "回头", "过两天", "等你", "换", "期限", "到期", "认账", "认下",
    "交数", "销",
)


def _looks_like_promise(line: str) -> bool:
    """粗筛承诺句；只用于记忆提示，不参与硬门禁。"""
    s = str(line or "")
    return any(m in s for m in _PROMISE_MARKERS)


def _brief_action(actor: str, action: str) -> str:
    """动作里已经带角色名时去掉重复前缀，避免记忆块出现“老钱：老钱……”。"""
    s = str(action or "").strip()
    if actor and s.startswith(actor):
        s = s[len(actor):].lstrip("：:，,、 ")
    return s


def _visible_to(event: dict[str, Any], actor: str) -> bool:
    if str(event.get("visibility") or "public") == "public":
        return True
    return actor in [str(x) for x in (event.get("perceived_by") or [])]


@dataclass
class ChapterRunMemory:
    """本章内的运行记忆：每场结束确定性提取，喂给后面的场。

    只活在本次生成里，不写 `canon/memory`；正式采纳后仍由
    `write_character_memory_from_events()` 写跨章记忆。
    """

    chapter: int
    pov: str
    scenes: list[dict[str, Any]] = field(default_factory=list)

    def add_scene(self, scene: dict[str, Any], events: list[dict[str, Any]]) -> None:
        present = [str(n) for n in (scene.get("present") or []) if str(n)]
        rows: dict[str, dict[str, Any]] = {}
        for name in present:
            rows[name] = {
                "knows": [], "did": [], "said": [], "promised": [],
                "saw": [], "heard": [], "told_by": [], "unresolved": [],
            }

        for e in events:
            actor = str(e.get("actor") or "")
            action = _brief_action(actor, _text(e.get("action")))
            line = _text(e.get("line"))
            target = str(e.get("target") or "")
            for name in present:
                if not _visible_to(e, name):
                    continue
                row = rows[name]
                if actor == name:
                    if action:
                        row["did"].append(action)
                    if line:
                        row["said"].append(line)
                        if _looks_like_promise(line):
                            row["promised"].append(line)
                else:
                    if action:
                        row["saw"].append(f"{actor}：{action}")
                    if line:
                        row["heard"].append(f"{actor}：{line}")
                if line and target == name and actor != name:
                    row["told_by"].append(f"{actor}对我说：{line}")

        if scene.get("result"):
            rows.setdefault(self.pov, {
                "knows": [], "did": [], "said": [], "promised": [],
                "saw": [], "heard": [], "told_by": [], "unresolved": [],
            })["knows"].append(f"本场落点：{scene['result']}")
        else:
            rows.setdefault(self.pov, {
                "knows": [], "did": [], "said": [], "promised": [],
                "saw": [], "heard": [], "told_by": [], "unresolved": [],
            })["unresolved"].append(f"本场目标未明确落地：{scene.get('goal') or '（未写）'}")

        for row in rows.values():
            for key in row:
                # 去重 + 限量，防止一场 8 回合把下一场 prompt 撑爆。
                row[key] = list(dict.fromkeys(row[key]))[:6]

        self.scenes.append({
            "index": len(self.scenes) + 1,
            "title": _text(scene.get("title")) or f"第{len(self.scenes) + 1}场",
            "location": _text(scene.get("location")),
            "time": _text(scene.get("time")),
            "characters": rows,
        })

    def text_for(self, actor: str, max_chars: int = 1800) -> str:
        rows: list[str] = []
        labels = (
            ("knows", "你知道"),
            ("promised", "你答应过"),
            ("said", "你说过"),
            ("told_by", "别人对你说"),
            ("heard", "你听见"),
            ("saw", "你看见"),
            ("did", "你做过"),
            ("unresolved", "还没解决"),
        )
        for s in self.scenes:
            row = (s.get("characters") or {}).get(actor)
            if not row:
                continue
            lines = [f"第{s.get('index')}场｜{s.get('title')}"]
            for key, label in labels:
                vals = [str(x).strip() for x in (row.get(key) or []) if str(x).strip()]
                if vals:
                    lines.append(f"- {label}：" + "；".join(vals[:2]))
            rows.append("\n".join(lines))
        text = "\n\n".join(rows).strip()
        return text[:max_chars]

    def as_doc(self) -> dict[str, Any]:
        return {"chapter": int(self.chapter), "pov": self.pov, "scenes": self.scenes}


def _combined_memory_text(
    cross_mem: dict[str, Any] | None,
    run_mem: ChapterRunMemory | None,
    actor: str,
) -> str:
    cross = _memory_text(cross_mem or {})
    run = run_mem.text_for(actor) if run_mem else ""
    if run:
        out = "【本章已经发生】\n" + run
        if cross and not cross.startswith("（没有跨章记忆"):
            out += "\n\n【前几章】\n" + cross
        return out
    return cross


def _save_memory_chapter(root: Path, name: str, chapter: int, entry: dict[str, Any], source: str) -> str:
    path = _memory_path(root, name)
    old: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(_read(path))
            if isinstance(loaded, dict):
                old = loaded
        except json.JSONDecodeError:
            old = {}
    chapters = [
        c for c in (old.get("chapters") or [])
        if isinstance(c, dict) and c.get("chapter") != int(chapter)
    ]
    chapters.append(entry)
    chapters = sorted(chapters, key=lambda c: int(c.get("chapter") or 0))[-5:]
    doc = {
        "character": name,
        "updated_at": datetime.now().isoformat(),
        "source": source,
        "chapters": chapters,
    }
    _write_json_verified(path, doc)
    return path.relative_to(Path(root).resolve()).as_posix()


def write_character_memory_from_events(root: Path, chapter: int, events_doc: dict[str, Any]) -> dict[str, Any]:
    """把已采纳章节的场景事件写成角色记忆（确定性，不调 LLM）。

    只写该角色真正感知到的东西：public 事件给在场者；private 事件只给
    perceived_by 里的人。本场 result 是作者级落点，只给 POV，不整句发给所有在场。
    每章覆盖同章旧记录，按章号保留最近 5 章。
    """
    scenes = events_doc.get("scenes") or []
    pov = str(events_doc.get("pov") or "")
    by_char: dict[str, dict[str, Any]] = {}
    for scene in scenes:
        present = [str(n) for n in (scene.get("present") or []) if str(n)]
        if not present:
            continue
        title = str(scene.get("title") or "")
        result = str(scene.get("result") or "").strip()
        private_notes = scene.get("private_notes") if isinstance(scene.get("private_notes"), dict) else {}
        for name in present:
            entry = by_char.setdefault(name, {
                "chapter": int(chapter),
                "title": title,
                "scenes": [],
                "knows": [],
                "saw": [],
                "heard": [],
                "told_by": [],
                "said": [],
                "promised": [],
                "secret": [],
                "unresolved": [],
            })
            if title and title not in entry["scenes"]:
                entry["scenes"].append(title)
            # 作者级落点只给 POV；其他人没有“全知结果”。
            if name == pov and result and result not in entry["knows"]:
                entry["knows"].append(f"本场落点：{result}")
            note = str(private_notes.get(name) or "").strip()
            if note and note not in entry["secret"]:
                entry["secret"].append(note)
            for e in scene.get("events") or []:
                actor = str(e.get("actor") or "")
                action = str(e.get("action") or "").strip()
                line = str(e.get("line") or "").strip()
                if not _visible_to(e, name):
                    continue
                if actor == name:
                    if action:
                        entry["knows"].append(f"你做过：{action}")
                    if line:
                        entry["said"].append(line)
                        if _looks_like_promise(line):
                            entry["promised"].append(line)
                else:
                    if action:
                        entry["saw"].append(f"{actor}：{action}")
                    if line:
                        entry["heard"].append(f"{actor}：{line}")
                if actor and line and str(e.get("target") or "") == name and actor != name:
                    entry["told_by"].append(f"{actor}对我说：{line}")
    paths: list[str] = []
    for name, entry in by_char.items():
        paths.append(_save_memory_chapter(
            root, name, chapter, entry,
            source=f"drafts/scene_第{int(chapter):02d}章_events.json",
        ))
    return {"ok": True, "characters": len(by_char), "paths": paths}


def _public_characters_block(chars: dict[str, dict[str, Any]]) -> str:
    """只给 bootstrap 的公开角色卡：不要 want_deep / believes_wrong / tension。"""
    rows = []
    for name, c in chars.items():
        rows.append({
            "name": name,
            "role": c.get("role"),
            "description": c.get("description"),
            "voice": c.get("voice"),
            "syntax_ban": c.get("syntax_ban"),
        })
    return json.dumps(rows, ensure_ascii=False, indent=2)


def _strip_withheld(card: str) -> str:
    """bootstrap 只喂可公开内容；含“必须扣留”的行整行剔除。"""
    return "\n".join(
        line for line in card.splitlines()
        if "必须扣留" not in line
    )


def _withheld_text(card: str) -> str:
    lines = [
        line.strip("- ").strip()
        for line in card.splitlines()
        if "必须扣留" in line
    ]
    return "\n".join(lines) or "（章纲卡未标必须扣留）"


def bootstrap_character_memory(
    root: Path,
    chapter: int = 1,
    model: str = "",
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """从已定稿正文/章纲 bootstrap 角色记忆；人工版第 1 章没有 scene events 时用。"""
    chars = load_characters(root)
    text = _read(root / "chapters" / f"第{int(chapter):02d}章.md")
    if not text.strip():
        raise SceneSimError(f"chapters/第{int(chapter):02d}章.md 不存在或为空，无法 bootstrap 角色记忆")
    card = _read(root / "outlines" / "02_章纲卡" / f"第{int(chapter):02d}章.md")
    state_doc: dict[str, Any] = {}
    try:
        loaded = json.loads(_read(root / "canon" / "character_state.json"))
        if isinstance(loaded, dict):
            state_doc = loaded.get("characters") or {}
    except json.JSONDecodeError:
        state_doc = {}
    state_rows = {}
    for name, entries in state_doc.items():
        if not isinstance(entries, list):
            continue
        for item in entries:
            if isinstance(item, dict) and int(item.get("chapter") or 0) == int(chapter):
                state_rows[name] = item.get("state") or {}
                break
    prompt = get_prompt("character_memory_bootstrap").render(
        chapter=str(chapter),
        chapter_text=text,
        chapter_card=_strip_withheld(card),
        characters=_public_characters_block(chars),
        state=json.dumps(state_rows, ensure_ascii=False, indent=2),
        forbidden=_withheld_text(card),
    )
    chat_fn = chat_fn or llm_service._chat
    r = chat_fn("writer", [{"role": "user", "content": prompt}],
                max_tokens=3000, timeout=360, model=model)
    if not r.get("ok"):
        raise SceneSimError(f"角色记忆提取失败：{r.get('error') or '未知错误'}")
    raw = llm_service.parse_json_loose(llm_service.strip_code_fence(r.get("text") or ""))
    body = raw.get("characters") if isinstance(raw, dict) else None
    if not isinstance(body, dict):
        raise SceneSimError("角色记忆提取结果缺 characters 对象")
    paths: list[str] = []
    for name in chars:
        row = body.get(name) if isinstance(body.get(name), dict) else {}
        entry = {
            "chapter": int(chapter),
            "title": f"第{int(chapter)}章",
            "scenes": [f"第{int(chapter)}章正文"],
            "knows": _as_list(row.get("knows"), 8),
            "saw": _as_list(row.get("saw"), 8),
            "heard": _as_list(row.get("heard"), 8),
            "told_by": _as_list(row.get("told_by"), 8),
            # bootstrap 不造“我说过/我答应过”；这两类只从正文场景事件回写。
            "said": [],
            "promised": [],
            # bootstrap 不从作者档案/章纲造秘密；秘密只能由私密事件/private_notes 写回。
            "secret": [],
            "unresolved": _as_list(row.get("unresolved"), 5),
        }
        paths.append(_save_memory_chapter(
            root, name, chapter, entry,
            source=f"chapters/第{int(chapter):02d}章.md",
        ))
    return {"ok": True, "characters": len(chars), "paths": paths}


def _char_card(c: dict[str, Any]) -> dict[str, Any]:
    """角色卡全文（只给本人，不给其他角色）。"""
    return {
        "name": _text(c.get("id") or c.get("name")),
        "role": _text(c.get("role")),
        "description": _text(c.get("description")),
        "voice": _text(c.get("voice")),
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
        ("人废", "满十道人废"),
        ("经手人", "认经手人"),
        ("书写机制", "书写机制"),
        ("也能看见朱字", "也能看见朱字"),
        ("历年死账", "历年死账"),
        ("来处", "朱字来处"),
        ("全挂周砚", "全挂周砚名下"),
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


def _normalize_plan(raw: Any, chars: dict[str, dict[str, Any]], chapter: int) -> dict[str, Any]:
    """校验并归一化场景计划；不合法直接报错，不猜。"""
    if not isinstance(raw, dict):
        raise SceneSimError("场景计划不是 JSON 对象")
    names = set(chars)
    scenes_raw = raw.get("scenes")
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise SceneSimError("场景计划缺少 scenes 数组")
    if len(scenes_raw) > 6:
        raise SceneSimError(f"场景太多（{len(scenes_raw)} 场），一章最多 6 场")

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
        if pov not in present:
            raise SceneSimError(f"第 {i} 场没有 POV「{pov}」在场（本书是第三人称限知，POV 必须在场）")
        goal = _text(s.get("goal"))
        if not goal:
            raise SceneSimError(f"第 {i} 场缺少 goal（本场要验收什么）")
        try:
            max_turns = int(s.get("max_turns") or 5)
        except (TypeError, ValueError):
            max_turns = 5
        max_turns = max(2, min(8, max_turns))
        # 单人场不要把独白拉成 5–7 回合；给 2 拍就够，戏不够宁可让叙述者写动作。
        if len(present) == 1:
            max_turns = min(max_turns, 2)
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

    return {
        "chapter": int(chapter),
        "pov": pov,
        "scenes": scenes,
        "public_facts": _as_list(raw.get("public_facts")),
        "must_not_say": _secret_list(raw.get("must_not_say")),
    }


def _hanzi_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def _dialogue_hanzi(text: str) -> int:
    """只统计中文引号内的汉字，用来守对白下限。"""
    total = 0
    for m in re.finditer(r"[“「]([^”」]*)[”」]", text or ""):
        total += _hanzi_count(m.group(1))
    return total


def _compress_if_over(
    text: str,
    chapter: int,
    model: str,
    chat_fn: ChatFn,
    cancel_check: Callable[[], bool] | None,
) -> str:
    """超过 2800 汉字时做一次压缩；只接受落在 2200–2800 的结果。"""
    if _hanzi_count(text) <= 2800:
        return text
    try:
        prompt = get_prompt("scene_compress").render(
            text=text,
            chapter_number=str(chapter),
        )
        r = chat_fn(
            "writer", [{"role": "user", "content": prompt}],
            max_tokens=16000, timeout=360, model=model,
            cancel_check=cancel_check,
        )
        if r.get("cancelled"):
            raise SceneSimCancelled("用户取消（压缩正文）")
        if r.get("ok"):
            out = llm_service.strip_code_fence((r.get("text") or "").strip())
            n = _hanzi_count(out)
            before_dialogue = _dialogue_hanzi(text)
            after_dialogue = _dialogue_hanzi(out)
            # 压缩只能砍旁白，不能拿对白换字数；对白掉超过 8% 或跌破 900 就拒收。
            dialogue_ok = after_dialogue >= max(900, int(before_dialogue * 0.92))
            if out and 2200 <= n <= 2800 and dialogue_ok:
                return out
    except SceneSimCancelled:
        raise
    except Exception:
        # 压缩失败不阻断主链路；原稿交回质检，由机检报超字。
        pass
    return text


def _plan_prompt(
    ctx: dict[str, Any],
    chapter: int,
    chars: dict[str, dict[str, Any]],
    instruction: str,
    numbers: dict[str, Any] | None = None,
    relations: str = "",
) -> str:
    card = _pick(ctx, "章纲卡")
    return get_prompt("scene_plan").render(
        chapter_card=card,
        characters=_characters_block(chars),
        chapter_number=str(chapter),
        instruction=instruction or "（无额外要求；按章纲卡拆场）",
        clock=_pick(ctx, "时间线"),
        numbers=_numbers_text(numbers or {}),
        relations=relations or "（无关系图谱；不要替角色编关系）",
    )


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
) -> dict[str, Any]:
    """用一次 LLM 调用把章纲卡拆成场景计划。"""
    chat_fn = chat_fn or llm_service._chat
    prompt = _plan_prompt(ctx, chapter, chars, instruction, numbers, relations)
    r = chat_fn(
        "writer", [{"role": "user", "content": prompt}],
        max_tokens=6000, timeout=300, model=model,
        cancel_check=cancel_check,
    )
    if r.get("cancelled"):
        raise SceneSimCancelled("用户取消（拆场）")
    if not r.get("ok"):
        raise SceneSimError(f"拆场模型调用失败：{r.get('error') or '未知错误'}")
    raw = llm_service.parse_json_loose(llm_service.strip_code_fence(r.get("text") or ""))
    try:
        return _normalize_plan(raw, chars, chapter)
    except SceneSimError as e:
        preview = _text(r.get("text"), 300)
        raise SceneSimError(f"拆场结果不合法：{e}；前 300 字：{preview}") from e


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
        self.events.append(event)
        self.turns_by_actor[actor] = self.turns_by_actor.get(actor, 0) + 1
        return event

    def turn_count(self) -> int:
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
    """给回合一个自然说话区间；不再按句长区间下“每句配额”。"""
    voice = _text(card.get("voice"))
    m = re.search(r"句长中位\s*(\d+)\s*[–\-~至]\s*(\d+)\s*字", voice)
    if m:
        lo, hi = m.group(1), m.group(2)
        return f"2–3 句，合计 30–60 字；至少两句完整话，长短句混用，不要只丢一句电报。你的声纹中位是 {lo}–{hi} 字，但这是事后统计，不是每句都要卡的数字；数字多时拆成 2–3 个短句，一句一个数。"
    return "2–3 句，合计 30–60 字；至少两句完整话，长短句混用，像人说话，不要只丢一句电报。"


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
        # 27 字的整句在周砚 4-9 卡上也可能是自然口语，交给章级中位检查，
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
                lines.append(f"- {e['actor']}：沉默")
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


def generate_turn(
    state: SceneState,
    actor: str,
    turn_index: int,
    model: str = "",
    chat_fn: ChatFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """让一个角色 agent 出**一个结构化回合**；不合格重试一次。"""
    chat_fn = chat_fn or llm_service._chat
    scene = state.scene
    scene_public = {k: v for k, v in scene.items() if k != "private_notes"}
    card = _char_card(state.characters[actor])
    correction = "（无）"
    last_error = ""
    for _attempt in range(2):
        prompt = get_prompt("scene_character").render(
            character_name=actor,
            character_card=json.dumps(card, ensure_ascii=False, indent=2),
            scene=json.dumps(scene_public, ensure_ascii=False, indent=2),
            props="；".join(scene.get("props") or []) or "（无）",
            must_hit="；".join(scene.get("must_hit") or []) or "（无）",
            voice_guide=_voice_guide(card),
            observation=_observation_text(state, actor),
            memory=_combined_memory_text(
                state.memories.get(actor) or {}, state.chapter_memory, actor,
            ),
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
            raise SceneSimError(f"{actor} 角色回合模型失败：{r.get('error') or '未知错误'}")
        raw = llm_service.parse_json_loose(llm_service.strip_code_fence(r.get("text") or ""))
        try:
            turn = _normalize_turn(raw, actor, scene["present"])
        except SceneSimError as e:
            last_error = str(e)
            correction = last_error
            continue
        # 沉默回合没有台词/动作，不跑扣留与声纹扫描；但仍记一个 silence 事件。
        if turn["pass"]:
            return turn
        if turn["secret_leak"]:
            last_error = "这一回合把必须扣留的事说破了；重写，不要说出来"
            correction = last_error
            continue
        hits = must_not_say_hits(turn["line"] + "\n" + turn["action"], scene.get("must_not_say") or [])
        state.must_not_say_checked += 1
        if hits:
            # 不靠模型自报 secret_leak：命中 must_not_say 原文就重写。
            state.must_not_say_hits += len(hits)
            state.must_not_say_rewrites += 1
            last_error = f"这一回合命中必须扣留项：{hits[:2]}；重写，不要说出来"
            correction = last_error
            continue
        errors = validate_turn_voice(actor, turn["line"], state.characters, scene["present"])
        if errors:
            last_error = "；".join(errors)
            correction = last_error
            continue
        return turn
    raise SceneSimError(f"{actor} 第 {turn_index} 回合两次不合格：{last_error}")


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
) -> SceneState:
    state = SceneState(
        scene=scene, characters=characters, pov=pov,
        memories=memories or {}, chapter_memory=chapter_memory,
    )
    max_turns = int(scene.get("max_turns") or 5)
    for i in range(1, max_turns + 1):
        if cancel_check is not None and cancel_check():
            raise SceneSimCancelled("用户取消（场景回合）")
        actor = pick_next_actor(state)
        turn = generate_turn(
            state, actor, i, model=model, chat_fn=chat_fn, cancel_check=cancel_check
        )
        state.apply(turn)
        if progress:
            progress(i, f"{scene.get('title')}：{actor} 第 {i}/{max_turns} 回合")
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
                out.append(f"{e['seq']}. {e['actor']}：沉默，没接话")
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
        pov=plan.get("pov") or "周砚",
        must_not_say="；".join(plan.get("must_not_say") or []) or "（无）",
        public_facts="；".join(plan.get("public_facts") or []) or "（无）",
        clock=_pick(ctx, "时间线"),
        numbers=_numbers_text(numbers or {}),
        chapter_number=str(chapter),
        instruction=instruction or "（无额外要求）",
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
    return {
        "ok": True,
        "text": text,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
    }


# ---------------------------------------------------------------------------
# 落盘 / 入口
# ---------------------------------------------------------------------------


def _json_text(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _write_json_verified(path: Path, obj: Any) -> None:
    """T3：写盘后读回，不一致直接报错。"""
    text = _json_text(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != text:
        raise SceneSimError(f"写入后读回不一致：{path}")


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
) -> dict[str, Any]:
    """场景模拟主入口。返回 {ok,text,...}，由现有生成链路落草稿/质检/机检。"""
    try:
        chars = load_characters(root)
        numbers = load_numbers(root)
        memories = load_character_memories(root, chars)
        world_relations = load_world_relations(root)
        chat_fn = chat_fn or llm_service._chat
        cancel_check = _cancel_check(hooks)
        plan_path = safe_join(root, _scene_rel(chapter, "plan"))
        events_path = safe_join(root, _scene_rel(chapter, "events"))
        memory_path = safe_join(root, _scene_rel(chapter, "memory"))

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
            )
            source = "llm" if source != "stale_card" else "llm_stale_card"
        plan = _normalize_plan(plan, chars, chapter)
        # 全局扣留项必须下发到每一场；否则角色 agent 只看到本场空数组，
        # 会在对白里把“抚恤/病故/赵包头”这类后文信息提前说破。
        global_must = list(plan.get("must_not_say") or [])
        for scene in plan["scenes"]:
            merged = list(dict.fromkeys(global_must + list(scene.get("must_not_say") or [])))
            scene["must_not_say"] = merged
            scene["numbers"] = numbers
            scene["relations"] = relations_text(
                relations_for_scene(world_relations, scene, chars), limit=6,
            )
        if save:
            _write_json_verified(plan_path, {**plan, "source": source,
                                              "card_sig": card_sig,
                                              "created_at": datetime.now().isoformat()})

        run_memory = ChapterRunMemory(chapter=chapter, pov=plan["pov"])
        states: list[SceneState] = []
        total = len(plan["scenes"])
        for si, scene in enumerate(plan["scenes"], 1):
            if cancel_check is not None and cancel_check():
                raise SceneSimCancelled("用户取消（下一场前）")
            _progress(hooks, 36 + int(42 * (si - 1) / max(1, total)),
                      f"场景 {si}/{total}：{scene.get('title')}")
            st = simulate_scene(
                scene, chars, plan["pov"], memories=memories,
                chapter_memory=run_memory, model=model, chat_fn=chat_fn,
                cancel_check=cancel_check,
                progress=lambda i, note, _si=si: _progress(
                    hooks, 36 + int(42 * ((_si - 1) + i / max(1, int(scene.get("max_turns") or 5))) / max(1, total)),
                    note,
                ),
            )
            run_memory.add_scene(scene, st.events)
            states.append(st)

        memory_doc = run_memory.as_doc()
        if save:
            _write_json_verified(memory_path, memory_doc)

        events_doc = {
            "chapter": int(chapter),
            "pov": plan["pov"],
            "plan_path": _scene_rel(chapter, "plan").replace("\\", "/"),
            "memory_path": _scene_rel(chapter, "memory").replace("\\", "/"),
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

        _progress(hooks, 82, "合成正文（叙述者）…")
        comp = compose_chapter(
            plan, states, ctx, chapter, instruction=instruction, model=model,
            chat_fn=chat_fn, cancel_check=cancel_check, numbers=numbers,
        )
        _progress(hooks, 92, "场景模拟完成，准备质检")

        return {
            **comp,
            "scene_sim": {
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
            },
            "plan": plan,
            "scenes": [
                {"scene": s.scene, "events": s.events} for s in states
            ],
        }
    except SceneSimCancelled as e:
        return {"ok": False, "cancelled": True, "error": str(e)}
    except SceneSimError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        # 不把未预期异常吞成“成功”；返回可读错误，让上层保留草稿/任务轨迹。
        return {"ok": False, "error": f"场景模拟异常：{type(e).__name__}: {e}"}
