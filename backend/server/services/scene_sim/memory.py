"""SceneSim 角色记忆：跨章记忆读取/写入、本章运行记忆、bootstrap（不自动建设定）。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.path_safety import safe_join
from server.prompting.registry import get_prompt
from server.services import llm_service
from server.services.scene_sim.primitives import (
    ChatFn,
    SceneSimError,
    write_json_verified as _write_json_verified,
)
from server.services.scene_sim.world import (
    as_list as _as_list,
    clean_text as _text,
    load_characters,
    read_text as _read,
)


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
        """按在场人记录本场见闻与言行，去重限量后追加场景。"""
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
        """渲染指定角色的历场记忆文本，按上限截断。"""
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
        """导出章级记忆为可序列化字典。"""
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
