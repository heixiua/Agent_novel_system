"""一键开书：从零生成书级材料 + 第 1 章章纲卡，再调用现有章节生成链路写第 1 章。

边界：
- 只负责“开书材料 + 第 1 章”的编排；章节生成/质检/采纳复用 production 的 _async_generate，
  不在本模块另造一套 gates。
- 所有写盘都读回校验（T3）；模型输出 JSON 解析失败要明确报错，不静默产空书。
- 拆成三次模型调用：核心卡 → 世界观/口径表/卷纲 → 第 1 章卡，
  避免单次 JSON 过长被截断（2026-12-07 实测 deepseek-v4-pro 一次输出会截在 characters）。
- 任务化执行，进度写 task.step/checkpoint，前端可轮询。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.db import get_session_factory
from lib.models import Book, Chapter, User
from server.prompting.registry import get_prompt
from server.services import llm_service


def _write_verified(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 统一换行：模型/JSON 里混进裸 CR 时，read_text 的通用换行会把 \r 转成 \n，
    # 不先归一化就会被 T3 读回校验误判成“写入后不一致”。
    body = text.replace("\r\n", "\n").replace("\r", "\n").rstrip() + "\n"
    path.write_text(body, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != body:
        raise RuntimeError(f"写入后读回不一致：{path}")


def _save_raw(book: Book, stage: str, text: str) -> str:
    """解析失败时把原始输出留档，便于定位是截断、围栏还是脏字；不阻断主流程。"""
    try:
        p = Path(book.content_root) / "drafts" / f"_bootstrap_{stage}_raw.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text or "", encoding="utf-8", newline="\n")
        return str(p)
    except Exception:
        return ""


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return "；".join(_text(x) for x in v if _text(x))
    return str(v).strip()


def _require(pkg: dict, key: str) -> str:
    val = _text(pkg.get(key))
    if not val:
        raise ValueError(f"模型输出缺字段：{key}")
    return val


def _pick(pkg: dict, target: str, keys: tuple[str, ...]) -> None:
    if _text(pkg.get(target)):
        return
    for k in keys:
        if _text(pkg.get(k)):
            pkg[target] = pkg[k]
            return


def _normalize_core(raw: dict) -> dict:
    pkg = dict(raw or {})
    pkg["title"] = _text(pkg.get("title")) or "未命名"
    pkg["logline"] = _text(pkg.get("logline")) or ""
    pkg["setting"] = _text(pkg.get("setting")) or ""
    themes = pkg.get("themes")
    pkg["themes"] = [str(x).strip() for x in themes if str(x).strip()] if isinstance(themes, list) else []

    prot = pkg.get("protagonist")
    pkg["protagonist"] = prot if isinstance(prot, dict) else {}
    chars = pkg.get("characters")
    pkg["characters"] = [c for c in chars if isinstance(c, dict)] if isinstance(chars, list) else []

    prot_name = _text(pkg["protagonist"].get("name"))
    if not prot_name and pkg["characters"]:
        pkg["protagonist"] = pkg["characters"][0]
        prot_name = _text(pkg["protagonist"].get("name"))
    if prot_name and not any(_text(c.get("name")) == prot_name for c in pkg["characters"]):
        pkg["characters"].insert(0, {
            "name": prot_name,
            "role": "主角",
            "description": _text(pkg["protagonist"].get("identity")),
            "voice": _text(pkg["protagonist"].get("voice")),
            "syntax_ban": "",
        })
    if not pkg["characters"]:
        raise ValueError("核心卡没有 characters（至少要有主角）")

    seed = pkg.get("chapter_seed")
    if not isinstance(seed, dict):
        seed = {"opening_event": _text(seed)} if _text(seed) else {}
    pkg["chapter_seed"] = {
        "opening_event": _text(seed.get("opening_event")) or _text(pkg["logline"]) or "主角被卷入一件必须当场付出代价的事",
        "chapter_question": _text(seed.get("chapter_question")) or "他能不能活过这一章？",
        "ending_hook": _text(seed.get("ending_hook")) or "一个下一章必须回应的具体危险",
    }
    return pkg


def _han_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


_WORLD_BLOCKS = (
    ("世界观设定", "worldview_md"),
    ("口径表", "canon_md"),
    ("总纲", "outline_md"),
    ("卷纲", "volume_md"),
    ("卷弧", "arc_md"),
)


def _parse_world_text(text: str) -> dict:
    """解析五块纯文本世界观（2026-12-08）。

    为什么不用 JSON：五块合计 3000+ 汉字，JSON 要求把换行转义成 \\n，
    模型在长文本里极易漏转义 → 整份解析失败。分隔符格式没有转义问题，
    且截断时能看出缺哪一块。
    """
    t = (text or "").split("<<<END>>>")[0]
    pat = re.compile(r"<<<\s*(世界观设定|口径表|总纲|卷纲|卷弧)\s*>>>")
    hits = list(pat.finditer(t))
    if not hits:
        raise ValueError("世界观输出没有块分隔符（应为 <<<世界观设定>>> … <<<END>>>）")
    out: dict[str, str] = {}
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(t)
        key = dict(_WORLD_BLOCKS)[m.group(1)]
        body = t[m.end():end].strip()
        if body:
            out[key] = body
    return out


def _check_sections(md: str, required: tuple[str, ...], label: str) -> None:
    missing = [h for h in required if h not in md]
    if missing:
        raise ValueError(f"{label}缺节：{'、'.join(missing)}")


def _normalize_world(raw: Any) -> dict:
    """世界观：支持新五块纯文本 + 旧 JSON 三字段（旧书重跑兼容）。"""
    if isinstance(raw, str):
        pkg = _parse_world_text(raw)
    elif isinstance(raw, dict):
        pkg = dict(raw)
        _pick(pkg, "worldview_md", ("worldview_md", "worldview", "world_setting"))
        _pick(pkg, "canon_md", ("canon_md", "canon", "hard_facts"))
        _pick(pkg, "outline_md", ("outline_md", "outline", "master_outline"))
        _pick(pkg, "volume_md", ("volume_md", "volume", "volume_outline"))
        _pick(pkg, "arc_md", ("arc_md", "arc", "volume_arc"))
    else:
        raise ValueError("世界观输出不是文本也不是对象")

    for key in ("worldview_md", "canon_md", "outline_md", "volume_md", "arc_md"):
        _require(pkg, key)

    _check_sections(pkg["worldview_md"], (
        "## 一、力量体系", "## 二、势力版图", "## 三、地理与交通", "## 四、资源与经济",
        "## 五、规则与代价", "## 六、禁忌与恐惧", "## 七、开篇切入点"), "世界观")
    _check_sections(pkg["outline_md"], (
        "## 一、一句话卖点", "## 二、核心冲突引擎", "## 三、主角弧", "## 四、卷结构",
        "## 五、语言方案", "## 六、群像落位", "## 七、写作硬约束"), "总纲")
    _check_sections(pkg["volume_md"], ("## 卷目标", "## 弧表", "## 卷末变化"), "卷纲")
    if len(re.findall(r"^###\s*弧", pkg["arc_md"], re.M)) < 2:
        raise ValueError("卷弧至少要有两节 `### 弧N：…`")
    if pkg["canon_md"].count("|") < 10:
        raise ValueError("口径表不像表格（至少 8 行、每行两竖线）")
    if sum(1 for line in pkg["canon_md"].splitlines() if line.strip().startswith("|")) < 10:
        raise ValueError("口径表少于 8 行数据（表头与分隔线不算）")

    # 下限只防“整块没写/写一半”，不按提示词上限卡死：
    # 2026-12-08 实包实测同一模型 volume 输出在 171–241 之间波动，
    # 但弧表 4 条、每条都有得失，内容可用。按单块字数卡会把能用的书挡在门外。
    # 卷纲与卷弧合并计量：卷纲写得紧凑、卷弧写细节，本来就是分工。
    floors = {"worldview_md": 400, "canon_md": 120, "outline_md": 250}
    short = [f"{k}={_han_count(pkg[k])}<{v}" for k, v in floors.items()
             if _han_count(pkg[k]) < v]
    vol_chars = _han_count(pkg["volume_md"]) + _han_count(pkg["arc_md"])
    if vol_chars < 450:
        short.append(f"volume_md+arc_md={vol_chars}<450")
    if _han_count(pkg["volume_md"]) < 100 or _han_count(pkg["arc_md"]) < 100:
        short.append(f"volume={_han_count(pkg['volume_md'])}/arc={_han_count(pkg['arc_md'])} 单块<100")
    if short:
        raise ValueError("书级材料过短（汉字数）：" + "、".join(short))
    return pkg


def _as_list(v: Any) -> list:
    return v if isinstance(v, list) else []


def _normalize_graph(raw: Any) -> dict:
    """结构化世界图谱：数量、必填字段、id 引用全部代码校验（2026-12-08）。

    参考 AI-Novel-Writing-Assistant 的 worldDraftGenerationSchema + postValidate：
    弱势力（没有 objective/pressure 的）不许进图谱，否则装配时等于没约束。
    """
    if not isinstance(raw, dict):
        raise ValueError("图谱不是 JSON 对象")
    pkg = dict(raw)
    power = pkg.get("power") if isinstance(pkg.get("power"), dict) else {}
    realms = [r for r in _as_list(power.get("realms")) if isinstance(r, dict)]
    rules = [r for r in _as_list(power.get("rules")) if isinstance(r, dict)]
    factions = [f for f in _as_list(pkg.get("factions")) if isinstance(f, dict)]
    forces = [f for f in _as_list(pkg.get("forces")) if isinstance(f, dict)]
    locations = [x for x in _as_list(pkg.get("locations")) if isinstance(x, dict)]
    relations = [x for x in _as_list(pkg.get("relations")) if isinstance(x, dict)]
    resources = [x for x in _as_list(pkg.get("resources")) if isinstance(x, dict)]
    entries = [x for x in _as_list(pkg.get("entries")) if isinstance(x, dict)]
    problems: list[str] = []

    for i, r in enumerate(realms, 1):
        for k in ("name", "breakthrough", "cost", "combat"):
            if not _text(r.get(k)):
                problems.append(f"realms[{i}] 缺 {k}")
        r["rank"] = i
    for i, r in enumerate(rules, 1):
        for k in ("name", "cost", "boundary", "enforcement"):
            if not _text(r.get(k)):
                problems.append(f"rules[{i}] 缺 {k}")
    for i, f in enumerate(factions, 1):
        for k in ("name", "position", "goal", "resources"):
            if not _text(f.get(k)):
                problems.append(f"factions[{i}] 缺 {k}")
    force_names = {_text(f.get("name")) for f in forces if _text(f.get("name"))}
    faction_names = {_text(f.get("name")) for f in factions if _text(f.get("name"))}
    for i, f in enumerate(forces, 1):
        for k in ("name", "type", "resources", "objective", "pressure", "narrative_role"):
            if not _text(f.get(k)):
                problems.append(f"forces[{i}] 缺 {k}")
        fac = _text(f.get("faction"))
        if fac and fac not in faction_names:
            problems.append(f"forces[{i}].faction「{fac}」不在 factions 里")
    for i, x in enumerate(locations, 1):
        for k in ("name", "type", "region", "terrain", "entry_constraint", "exit_cost"):
            if not _text(x.get(k)):
                problems.append(f"locations[{i}] 缺 {k}")
        cf = _text(x.get("controlling_force"))
        if cf and cf not in force_names:
            problems.append(f"locations[{i}].controlling_force「{cf}」不在 forces 里")
    for i, x in enumerate(relations, 1):
        for k in ("source", "target", "relation"):
            if not _text(x.get(k)):
                problems.append(f"relations[{i}] 缺 {k}")
        if _text(x.get("source")) and _text(x.get("source")) not in force_names:
            problems.append(f"relations[{i}].source「{x.get('source')}」不在 forces 里")
        if _text(x.get("target")) and _text(x.get("target")) not in force_names:
            problems.append(f"relations[{i}].target「{x.get('target')}」不在 forces 里")
    for i, x in enumerate(resources, 1):
        for k in ("name", "unit", "price", "scarcity"):
            if not _text(x.get(k)):
                problems.append(f"resources[{i}] 缺 {k}")
        c = _text(x.get("controller"))
        if c and c not in force_names:
            problems.append(f"resources[{i}].controller「{c}」不在 forces 里")
    for i, x in enumerate(entries, 1):
        for k in ("title", "setup", "first_conflict", "stakes"):
            if not _text(x.get(k)):
                problems.append(f"entries[{i}] 缺 {k}")

    counts = {"realms": (len(realms), 4, 6), "rules": (len(rules), 3, 5),
              "factions": (len(factions), 3, 5), "forces": (len(forces), 4, 7),
              "locations": (len(locations), 5, 7), "relations": (len(relations), 4, 99),
              "resources": (len(resources), 4, 6), "entries": (len(entries), 2, 3)}
    for key, (n, lo, hi) in counts.items():
        if n < lo or n > hi:
            problems.append(f"{key} 数量 {n}，要求 {lo}–{hi}")
    if problems:
        raise ValueError("世界图谱不合格：" + "；".join(problems[:10]))

    graph = {
        "power": {"system": _text(power.get("system")), "realms": realms, "rules": rules},
        "factions": factions, "forces": forces, "locations": locations,
        "relations": relations, "resources": resources, "entries": entries,
    }
    graph["assessment"] = {
        "completeness_score": 100,
        "ready_for_novel_use": True,
        "missing_parts": [],
        "counts": {k: v[0] for k, v in counts.items()},
    }
    return graph


def _require_fields(items: list[dict], fields: tuple[str, ...], label: str, problems: list[str]) -> None:
    for i, item in enumerate(items, 1):
        for k in fields:
            if not _text(item.get(k)):
                problems.append(f"{label}[{i}] 缺 {k}")


def _check_graph_power(pkg: Any) -> dict:
    """力量体系分块校验：一次只让模型产一小块，失败能单独重试。"""
    if not isinstance(pkg, dict):
        raise ValueError("力量体系不是 JSON 对象")
    power = pkg.get("power") if isinstance(pkg.get("power"), dict) else {}
    realms = [r for r in _as_list(power.get("realms")) if isinstance(r, dict)]
    rules = [r for r in _as_list(power.get("rules")) if isinstance(r, dict)]
    problems: list[str] = []
    _require_fields(realms, ("name", "breakthrough", "cost", "combat"), "realms", problems)
    _require_fields(rules, ("name", "cost", "boundary", "enforcement"), "rules", problems)
    if not 4 <= len(realms) <= 6:
        problems.append(f"realms 数量 {len(realms)}，要求 4–6")
    if not 3 <= len(rules) <= 5:
        problems.append(f"rules 数量 {len(rules)}，要求 3–5")
    if problems:
        raise ValueError("力量体系不合格：" + "；".join(problems[:8]))
    for i, r in enumerate(realms, 1):
        r["rank"] = i
    return {"power": {"system": _text(power.get("system")), "realms": realms, "rules": rules}}


def _check_graph_forces(pkg: Any) -> dict:
    if not isinstance(pkg, dict):
        raise ValueError("势力与关系不是 JSON 对象")
    factions = [f for f in _as_list(pkg.get("factions")) if isinstance(f, dict)]
    forces = [f for f in _as_list(pkg.get("forces")) if isinstance(f, dict)]
    relations = [x for x in _as_list(pkg.get("relations")) if isinstance(x, dict)]
    problems: list[str] = []
    _require_fields(factions, ("name", "position", "goal", "resources"), "factions", problems)
    _require_fields(forces, ("name", "type", "resources", "objective", "pressure", "narrative_role"), "forces", problems)
    _require_fields(relations, ("source", "target", "relation"), "relations", problems)
    if not 3 <= len(factions) <= 5:
        problems.append(f"factions 数量 {len(factions)}，要求 3–5")
    if not 4 <= len(forces) <= 7:
        problems.append(f"forces 数量 {len(forces)}，要求 4–7")
    if len(relations) < 4:
        problems.append(f"relations 数量 {len(relations)}，要求 ≥4")
    faction_names = {_text(f.get("name")) for f in factions if _text(f.get("name"))}
    force_names = {_text(f.get("name")) for f in forces if _text(f.get("name"))}
    for i, f in enumerate(forces, 1):
        fac = _text(f.get("faction"))
        if fac and fac not in faction_names:
            problems.append(f"forces[{i}].faction「{fac}」不在 factions 里")
    for i, x in enumerate(relations, 1):
        for k in ("source", "target"):
            if _text(x.get(k)) and _text(x.get(k)) not in force_names:
                problems.append(f"relations[{i}].{k}「{x.get(k)}」不在 forces 里")
    if problems:
        raise ValueError("势力与关系不合格：" + "；".join(problems[:8]))
    return {"factions": factions, "forces": forces, "relations": relations}


def _check_graph_places(pkg: Any, force_names: set[str]) -> dict:
    if not isinstance(pkg, dict):
        raise ValueError("地点与资源不是 JSON 对象")
    locations = [x for x in _as_list(pkg.get("locations")) if isinstance(x, dict)]
    resources = [x for x in _as_list(pkg.get("resources")) if isinstance(x, dict)]
    entries = [x for x in _as_list(pkg.get("entries")) if isinstance(x, dict)]
    problems: list[str] = []
    _require_fields(locations, ("name", "type", "region", "terrain", "entry_constraint", "exit_cost"), "locations", problems)
    _require_fields(resources, ("name", "unit", "price", "scarcity"), "resources", problems)
    _require_fields(entries, ("title", "setup", "first_conflict", "stakes"), "entries", problems)
    if not 5 <= len(locations) <= 7:
        problems.append(f"locations 数量 {len(locations)}，要求 5–7")
    if not 4 <= len(resources) <= 6:
        problems.append(f"resources 数量 {len(resources)}，要求 4–6")
    if not 2 <= len(entries) <= 3:
        problems.append(f"entries 数量 {len(entries)}，要求 2–3")
    for i, x in enumerate(locations, 1):
        cf = _text(x.get("controlling_force"))
        if cf and cf not in force_names:
            problems.append(f"locations[{i}].controlling_force「{cf}」不在 forces 里")
    for i, x in enumerate(resources, 1):
        c = _text(x.get("controller"))
        if c and c not in force_names:
            problems.append(f"resources[{i}].controller「{c}」不在 forces 里")
    if problems:
        raise ValueError("地点与资源不合格：" + "；".join(problems[:8]))
    return {"locations": locations, "resources": resources, "entries": entries}


def _brief(v: Any, limit: int = 80) -> str:
    s = _text(v).replace("\n", " ")
    return s[:limit]


def _setting_md(graph: dict) -> str:
    """把图谱压成人可读、且 canon_sync 能解析成设定卡的 md。"""
    lines = ["# 设定", ""]
    p = graph.get("power") or {}
    lines += ["## 力量体系", "", _text(p.get("system")) or "（待补）", ""]
    for r in p.get("realms") or []:
        lines.append(f"- {r['name']}（第{r['rank']}档）：破境 {_brief(r.get('breakthrough'), 40)}；"
                     f"代价 {_brief(r.get('cost'), 30)}；{_brief(r.get('combat'), 50)}")
    lines += ["", "## 势力版图", ""]
    for f in graph.get("factions") or []:
        lines.append(f"- {f['name']}：{_brief(f.get('position'), 40)}；要 {_brief(f.get('goal'), 30)}；"
                     f"手握 {_brief(f.get('resources'), 40)}")
    lines += ["", "## 地理与交通", ""]
    for x in graph.get("locations") or []:
        lines.append(f"- {x['name']}（{_brief(x.get('region'), 20)}·{_brief(x.get('terrain'), 20)}）："
                     f"进入需 {_brief(x.get('entry_constraint'), 30)}；离开代价 {_brief(x.get('exit_cost'), 30)}")
    lines += ["", "## 资源与经济", ""]
    for x in graph.get("resources") or []:
        lines.append(f"- {x['name']}：{_brief(x.get('unit'), 10)}／{_brief(x.get('price'), 30)}；"
                     f"稀缺因 {_brief(x.get('scarcity'), 30)}；控盘 {_brief(x.get('controller'), 20)}")
    lines += ["", "## 规则与代价", ""]
    for r in (p.get("rules") or []):
        lines.append(f"- {r['name']}：违反代价 {_brief(r.get('cost'), 30)}；"
                     f"边界 {_brief(r.get('boundary'), 30)}；执行者 {_brief(r.get('enforcement'), 20)}")
    return "\n".join(lines).rstrip()


def _locations_json(graph: dict) -> str:
    rows = []
    for x in graph.get("locations") or []:
        desc = "｜".join(z for z in [
            _brief(x.get("terrain"), 30), f"风险{_brief(x.get('risk_level'), 4)}",
            f"进入条件：{_brief(x.get('entry_constraint'), 30)}",
            f"离开代价：{_brief(x.get('exit_cost'), 30)}",
            f"控制：{_brief(x.get('controlling_force'), 20)}"] if z)
        rows.append({"name": x["name"], "type": _text(x.get("type")) or "地点",
                     "description": desc, "region": _text(x.get("region"))})
    return json.dumps({"locations": rows}, ensure_ascii=False, indent=2)


def _items_json(graph: dict) -> str:
    rows = []
    for x in graph.get("resources") or []:
        rows.append({
            "name": x["name"], "kind": "资源",
            "owner": _text(x.get("controller")),
            "state": {"unit": _text(x.get("unit")), "price": _text(x.get("price")),
                      "scarcity": _text(x.get("scarcity"))},
        })
    return json.dumps({"items": rows}, ensure_ascii=False, indent=2)


def _normalize_card(raw: dict, core: dict) -> dict:
    pkg = dict(raw or {})
    _pick(pkg, "chapter_card_md", ("chapter_card_md", "chapter_card", "card"))

    card = _require(pkg, "chapter_card_md")
    if not card.lstrip().startswith("# 章纲卡"):
        card = "# 章纲卡 · 第01章\n\n" + card
    required = ("## 一、章节作用", "## 二、章节梗概", "## 三、场景拍", "## 四、给写手的硬规则", "## 五、章末钩子")
    missing = [s for s in required if s not in card]
    if missing:
        raise ValueError("章纲卡缺结构：" + "、".join(missing))
    pkg["chapter_card_md"] = card

    cast = pkg.get("chapter_cast")
    pkg["chapter_cast"] = [c for c in cast if isinstance(c, dict)] if isinstance(cast, list) else []
    prot_name = _text((core.get("protagonist") or {}).get("name"))
    if prot_name and not any(_text(c.get("name")) == prot_name for c in pkg["chapter_cast"]):
        pkg["chapter_cast"].insert(0, {"name": prot_name, "level": "A", "purpose": "POV 主角"})

    fs = pkg.get("foreshadows")
    pkg["foreshadows"] = [f for f in fs if isinstance(f, dict)] if isinstance(fs, list) else []
    pkg["chapter_title"] = _text(pkg.get("chapter_title")) or "第01章"
    return pkg


def _characters_json(core: dict) -> str:
    chars = []
    for c in core["characters"]:
        name = _text(c.get("name"))
        if not name:
            continue
        chars.append({
            "id": name,
            "name": name,
            "role": _text(c.get("role")),
            "description": _text(c.get("description")),
            "voice": _text(c.get("voice")) or "按身份与处境说话，勿串味",
            "syntax_ban": _text(c.get("syntax_ban")) or "不要用不符合身份的现代腔",
        })
    return json.dumps({"characters": chars}, ensure_ascii=False, indent=2)


def _roles_md(core: dict) -> str:
    lines = ["# 角色", ""]
    for c in core["characters"]:
        name = _text(c.get("name"))
        if not name:
            continue
        lines += [f"## {name}", "", _text(c.get("description")) or "（身份待补）", "",
                  f"- 声纹：{_text(c.get('voice')) or '（待补）'}",
                  f"- 禁：{_text(c.get('syntax_ban')) or '（待补）'}", ""]
    return "\n".join(lines).rstrip()


def _cast_md(card: dict) -> str:
    rows = ["| 角色 | 级别 | 本章作用 |", "|---|---|---|"]
    for c in card["chapter_cast"]:
        name = _text(c.get("name"))
        if not name:
            continue
        level = _text(c.get("level")).upper()
        if level not in ("A", "B", "C"):
            level = "B"
        purpose = _text(c.get("purpose")) or "出场"
        rows.append(f"| {name} | {level} | {purpose} |")
    return "\n".join(rows)


def _foreshadow_json(card: dict) -> str:
    items = []
    for i, f in enumerate(card["foreshadows"], start=1):
        content = _text(f.get("content"))
        if not content:
            continue
        items.append({
            "id": f"F{i:03d}",
            "content": content,
            "type": _text(f.get("type")) or "single_beat",
            "status": "待回收",
            "planted_chapter": int(f.get("planted_chapter") or 1),
            "planned_recover_chapter": int(f.get("planned_recover_chapter") or 0),
        })
    return json.dumps({"items": items, "stats": {"total": len(items)}}, ensure_ascii=False, indent=2)


def _foreshadow_md(card: dict) -> str:
    """人源伏笔清单；`canon/伏笔.md` 是 canon_sync 的唯一人源，JSON 只是快照。"""
    lines = ["# 伏笔", ""]
    for i, f in enumerate(card["foreshadows"], start=1):
        content = _text(f.get("content"))
        if not content:
            continue
        ctype = _text(f.get("type")) or "single_beat"
        lines.append(
            f"- F{i:03d}｜{content}｜类型：{ctype}｜埋设：第1章｜状态：待回收｜回收：待定"
        )
    return "\n".join(lines).rstrip()


def _book_json(core: dict, book: Book) -> str:
    prot = core.get("protagonist") or {}
    data = {
        "name": book.name,
        "genre": book.genre,
        "style": book.style,
        "protagonist": _text(prot.get("name")),
        "one_line_idea": core.get("logline") or _text(prot.get("want")),
        "created": datetime.now().isoformat(),
        "phase": "drafting",
        "target_words": book.target_words,
        "worldview_source": "one-click bootstrap",
        "current_chapter": 1,
        "chapter_seed": core.get("chapter_seed"),
        "note": "一键开书生成；第 1 章为初稿，需人读复核。",
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def write_core(book: Book, core: dict) -> dict[str, str]:
    root = Path(book.content_root)
    files: dict[str, str] = {
        "canon/characters.json": _characters_json(core),
        "canon/角色.md": _roles_md(core),
        "outlines/00_元数据/book.json": _book_json(core, book),
    }
    for rel, text in files.items():
        if not text.strip():
            raise ValueError(f"核心卡文件为空：{rel}")
        _write_verified(root / rel, text)
    return files


async def _seed_blocked_chapter(session, book_id: str, number: int, draft_rel: str,
                                root: Path, title: str) -> dict:
    """P1 阻断自动采纳时，把草稿落成「第 1 章（草稿）」而不是留 0 章空书。

    边界：只建 status=draft 的章节记录，不封版、不宣称质检通过；
    `check_pass=false` 与 issues 仍原样回传给前端，用户打开就能看到 P1 待修。
    """
    draft = json.loads((root / draft_rel).read_text(encoding="utf-8"))
    text = str(draft.get("text") or "")
    if not text.strip():
        raise ValueError("草稿没有正文")
    rel = f"chapters/第{number:02d}章.md"
    _write_verified(root / rel, text)
    from sqlalchemy import select

    ch = (await session.execute(
        select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number)
    )).scalar_one_or_none()
    words = int(draft.get("words") or 0) or len(re.findall(r"[\u4e00-\u9fff]", text))
    md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    if ch is None:
        ch = Chapter(book_id=book_id, number=number, title=title or "",
                     rel_path=rel, md5=md5, word_count=words, status="draft")
        session.add(ch)
    else:
        ch.rel_path, ch.md5, ch.word_count = rel, md5, words
        ch.title = title or ch.title
        if not (ch.status or "").strip():
            ch.status = "draft"
    await session.commit()
    return {"rel_path": rel, "words": words, "status": "draft"}


def write_world(book: Book, world: dict, graph: dict | None = None) -> dict[str, str]:
    """写书级材料。文件名与 outline_audit 的四层链对齐：

    总纲_定稿.md → 卷纲_第1卷.md → 卷弧_第1卷.md → 细纲_第NN章.md
    旧版写的是 总纲_第1卷.md，判据找 总纲_定稿.md 找不到就静默跳过（2026-12-08 修）。
    """
    root = Path(book.content_root)
    files: dict[str, str] = {
        "outlines/01_大纲与规划/世界观设定.md": _require(world, "worldview_md"),
        "canon/口径表.md": _require(world, "canon_md"),
        "outlines/01_大纲与规划/总纲_定稿.md": _require(world, "outline_md"),
        "outlines/01_大纲与规划/卷纲_第1卷.md": _require(world, "volume_md"),
        "outlines/01_大纲与规划/卷弧_第1卷.md": _require(world, "arc_md"),
    }
    if graph:
        files["canon/世界观图谱.json"] = json.dumps(graph, ensure_ascii=False, indent=2)
        files["canon/设定.md"] = _setting_md(graph)
        files["canon/locations.json"] = _locations_json(graph)
        files["canon/items.json"] = _items_json(graph)
    for rel, text in files.items():
        if not text.strip():
            raise ValueError(f"书级文件为空：{rel}")
        _write_verified(root / rel, text)
    return files


def _append_foreshadows(root: Path, card: dict, chapter: int) -> dict[str, str]:
    """第 2 章以后只追加新伏笔，不覆盖已有 `伏笔.md`（人源）。"""
    items = [f for f in (card.get("foreshadows") or []) if isinstance(f, dict)]
    if not items:
        return {}
    p = root / "canon" / "伏笔.md"
    text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else "# 伏笔\n"
    if not text.strip():
        text = "# 伏笔\n"
    existing_ids = [int(m.group(1)) for m in re.finditer(r"(?m)^\s*[-*]\s*F(\d+)\b", text)]
    next_id = (max(existing_ids) if existing_ids else 0) + 1
    added: list[str] = []
    for f in items:
        content = _text(f.get("content"))
        if not content or content in text:
            continue
        ctype = _text(f.get("type")) or "single_beat"
        added.append(
            f"- F{next_id:03d}｜{content}｜类型：{ctype}｜埋设：第{chapter}章｜状态：待回收｜回收：待定"
        )
        next_id += 1
    if not added:
        return {}
    if not text.endswith("\n"):
        text += "\n"
    text += "\n".join(added) + "\n"
    _write_verified(p, text)
    return {"canon/伏笔.md": text}


def write_card(book: Book, card: dict, chapter: int = 1) -> dict[str, str]:
    """写第 N 章章纲卡 + 出场表。第 1 章同时写伏笔真源；后续章只追加伏笔。"""
    root = Path(book.content_root)
    files: dict[str, str] = {
        f"outlines/02_章纲卡/第{chapter:02d}章.md": _require(card, "chapter_card_md"),
        f"canon/chapter_cast_第{chapter:02d}章.md": _cast_md(card),
    }
    if chapter == 1:
        files["canon/foreshadow.json"] = _foreshadow_json(card)
        files["canon/伏笔.md"] = _foreshadow_md(card)
    else:
        files.update(_append_foreshadows(root, card, chapter))
    for rel, text in files.items():
        if not text.strip():
            raise ValueError(f"章纲卡文件为空：{rel}")
        _write_verified(root / rel, text)
    return files


async def run(payload: dict, hooks) -> dict:
    """worker runner：核心卡 → 世界观/卷纲 → 第 1 章卡 → 第 1 章正文/质检/采纳。"""
    book_id = str(payload.get("book_id") or "")
    user_id = str(payload.get("user_id") or "")
    premise = str(payload.get("premise") or "").strip()
    if not book_id or not user_id:
        return {"_failed": True, "error": "一键开书缺 book_id/user_id"}

    factory = get_session_factory()
    async with factory() as session:
        book = (await session.get(Book, book_id))
        user = (await session.get(User, user_id))
        if book is None:
            return {"_failed": True, "error": "小说不存在"}
        if user is None:
            return {"_failed": True, "error": "用户不存在"}

        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        ready = await llm_service.generation_readiness(user.id, "writer")
        if not ready.get("ready"):
            return {"_failed": True, "code": "NO_MODEL", "error": ready.get("hint")}
        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消"}

        writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
        hooks.progress("bootstrap", 6, "定书名、主角、核心冲突…")
        hooks.checkpoint({"stage": "bootstrap", "book_id": book_id})

        core_prompt = get_prompt("book_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or "（作者未给一句话设定，请按书名与题材自行建立一个能写长的高概念）",
            target_words=str(book.target_words or 200000),
        )
        r1 = llm_service._chat(
            "writer",
            [{"role": "user", "content": core_prompt}],
            max_tokens=6000,
            timeout=300,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r1.get("ok"):
            return {"_failed": True, "error": str(r1.get("error") or "核心卡模型调用失败")}
        raw_core = llm_service.parse_json_loose(r1.get("text") or "")
        if not isinstance(raw_core, dict):
            raw_path = _save_raw(book, "core", r1.get("text") or "")
            preview = (r1.get("text") or "")[:600].replace("\n", " ")
            return {"_failed": True, "error": f"核心卡没有返回合法 JSON（长度 {len(r1.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}

        # 核心卡与角色卡拆成两次短调用：单次 JSON 越长，越容易在 characters 中途截断。
        hooks.progress("bootstrap", 12, "核心已定；生成角色声纹与第 1 章种子…")
        cast_prompt = get_prompt("book_cast").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or "（作者未给一句话设定，请按书名与题材建立一个能写长的高概念）",
            setting=_text(raw_core.get("setting")) or "（核心卡未给世界一句话，按书名与设定补一条能逼主角做选择的规则）",
            protagonist=json.dumps(raw_core.get("protagonist") or {}, ensure_ascii=False, indent=2),
        )
        r1b = llm_service._chat(
            "writer",
            [{"role": "user", "content": cast_prompt}],
            max_tokens=6000,
            timeout=240,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r1b.get("ok"):
            # 旧格式核心卡可能已自带 characters / chapter_seed；有就继续，没有才失败。
            if not (isinstance(raw_core.get("characters"), list) and raw_core.get("characters")):
                return {"_failed": True, "error": str(r1b.get("error") or "角色卡模型调用失败")}
            raw_cast = {}
        else:
            raw_cast = llm_service.parse_json_loose(r1b.get("text") or "")
            if not isinstance(raw_cast, dict):
                raw_path = _save_raw(book, "cast", r1b.get("text") or "")
                preview = (r1b.get("text") or "")[:600].replace("\n", " ")
                return {"_failed": True, "error": f"角色卡没有返回合法 JSON（长度 {len(r1b.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}

        merged = dict(raw_core)
        merged.update(raw_cast or {})
        try:
            core = _normalize_core(merged)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡不完整：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（核心卡写盘前）"}
        try:
            core_files = write_core(book, core)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡写盘失败：{e}"}

        hooks.progress("world", 20, "核心卡已落盘；生成世界观、口径表与第 1 卷卷纲…")
        hooks.checkpoint({"stage": "world", "book_id": book_id, "files": sorted(core_files)})

        world_prompt = get_prompt("book_world").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or core["chapter_seed"]["opening_event"],
            setting=core["setting"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        )
        r2 = llm_service._chat(
            "writer",
            [{"role": "user", "content": world_prompt}],
            max_tokens=6000,
            timeout=240,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r2.get("ok"):
            return {"_failed": True, "error": str(r2.get("error") or "世界观模型调用失败")}
        world_text = r2.get("text") or ""
        raw_world = llm_service.parse_json_loose(world_text)
        try:
            world = _normalize_world(raw_world if isinstance(raw_world, dict) and raw_world.get("worldview_md")
                                     else world_text)
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "world", world_text)
            preview = world_text[:600].replace("\n", " ")
            return {"_failed": True, "error": f"世界观不完整：{e}（raw={raw_path}；前 600 字：{preview}）"}

        hooks.progress("world", 26, "书级材料已生成；正在压结构化世界图谱…")
        hooks.checkpoint({"stage": "graph", "book_id": book_id})

        def _graph_part(prompt_name: str, stage: str, validator, **vars_) -> dict:
            """一块一块生成：单次输出短、校验失败只重试这一块，不拖垮整本开书。"""
            prompt = get_prompt(prompt_name).render(**vars_)
            last_error, last_raw, raw_path = "", "", ""
            for attempt in (1, 2):
                body = prompt if attempt == 1 else (
                    prompt
                    + "\n\n## 上次输出不合格（只修下面列出的问题，重新输出完整 JSON）\n"
                    + last_error
                    + "\n\n## 上次输出（供你对照，不要照抄错误）\n"
                    + last_raw[:4000]
                    + "\n\n只输出修好的完整 JSON，不要解释。"
                )
                rr = llm_service._chat(
                    "writer",
                    [{"role": "user", "content": body}],
                    max_tokens=3000,
                    timeout=240,
                    model=writer_model,
                    cancel_check=hooks.cancelled,
                )
                if not rr.get("ok"):
                    last_error = str(rr.get("error") or "模型调用失败")
                    last_raw = rr.get("text") or ""
                    if attempt == 2:
                        raw_path = _save_raw(book, f"{stage}_fail", last_raw)
                        raise RuntimeError(f"{stage} 模型调用失败：{last_error}")
                    continue
                raw = rr.get("text") or ""
                try:
                    return validator(llm_service.parse_json_loose(raw))
                except Exception as e:  # noqa: BLE001
                    last_error, last_raw = str(e), raw
                    raw_path = _save_raw(book, f"{stage}_try{attempt}", raw)
            raise ValueError(f"{stage} 不合格：{last_error}（raw={raw_path}）")

        base = {
            "name": book.name,
            "genre": book.genre or "（未指定）",
            "style": book.style or "（未指定）",
            "setting": core["setting"],
            "protagonist": json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            "characters": json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            "worldview_md": world["worldview_md"],
            "canon_md": world["canon_md"],
            "volume_md": world["volume_md"],
        }
        graph = {}
        try:
            graph.update(_graph_part("book_world_graph_power", "world_graph_power",
                                     _check_graph_power, **base))
            forces_part = _graph_part("book_world_graph_forces", "world_graph_forces",
                                      _check_graph_forces, **base)
            graph.update(forces_part)
            force_names = {_text(f.get("name")) for f in forces_part["forces"] if _text(f.get("name"))}
            forces_json = json.dumps(
                [{"name": _text(f.get("name")), "type": _text(f.get("type"))}
                 for f in forces_part["forces"]], ensure_ascii=False, indent=1)
            places_part = _graph_part("book_world_graph_places", "world_graph_places",
                                      lambda pkg: _check_graph_places(pkg, force_names),
                                      forces_json=forces_json, **base)
            graph.update(places_part)
            graph = _normalize_graph(graph)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"世界图谱不合格：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（世界观写盘前）"}
        try:
            world_files = write_world(book, world, graph)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"世界观写盘失败：{e}"}

        hooks.progress("plan", 32, "书级材料已落盘；生成第 1 章章纲卡…")
        hooks.checkpoint({"stage": "plan", "book_id": book_id, "files": sorted(core_files) + sorted(world_files)})

        card_prompt = get_prompt("chapter_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            canon=world["canon_md"],
            volume=world["volume_md"] + "\n\n" + world["arc_md"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        )
        r3 = llm_service._chat(
            "writer",
            [{"role": "user", "content": card_prompt}],
            max_tokens=6000,
            timeout=240,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r3.get("ok"):
            return {"_failed": True, "error": str(r3.get("error") or "章纲卡模型调用失败")}
        raw_card = llm_service.parse_json_loose(r3.get("text") or "")
        if not isinstance(raw_card, dict):
            raw_path = _save_raw(book, "card", r3.get("text") or "")
            preview = (r3.get("text") or "")[:600].replace("\n", " ")
            return {"_failed": True, "error": f"章纲卡没有返回合法 JSON（长度 {len(r3.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}
        try:
            card = _normalize_card(raw_card, core)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"章纲卡不完整：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（章纲卡写盘前）"}
        try:
            card_files = write_card(book, card)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"章纲卡写盘失败：{e}"}

        # 书级/章级 canon 文件已经落盘，但资产面板读的是 DB 索引。
        # 这里不建索引，一键开书后“设定/角色/悬念”会全是 0（2026-12-07 实拍）。
        try:
            from server.services.canon_sync import sync_assets

            assets_sync = await sync_assets(session, book)
        except Exception as e:  # noqa: BLE001
            assets_sync = {"ok": False, "error": str(e)[:300]}

        hooks.progress("card", 42, "章纲卡已落盘；开始写第 1 章…")
        hooks.checkpoint({"stage": "card", "book_id": book_id,
                          "files": sorted(card_files), "assets_sync": assets_sync})

    # 复用现有生成/质检/采纳链路：不重复实现 gates，也不绕过 P1 阻断。
    from server.routers.production import _async_generate

    gen = await _async_generate({
        "book_id": book_id,
        "user_id": user_id,
        "chapter": 1,
        "instruction": "",
        "idem_key": f"bootstrap:{book_id}:ch01",
        "auto_apply": True,
        "repair_rounds": 2,
        "expand_short": True,
    }, hooks)
    if isinstance(gen, dict) and gen.get("_failed"):
        return gen
    gen = dict(gen or {})
    gen["book_id"] = book_id
    seeded = {}
    if gen.get("auto_apply_blocked") and gen.get("draft"):
        try:
            seeded = await _seed_blocked_chapter(
                session, book_id, 1, str(gen["draft"]), Path(book.content_root),
                str(card.get("chapter_title") or ""),
            )
            gen["seeded_draft"] = seeded
            gen["auto_apply_note"] = (
                str(gen.get("auto_apply_note") or "")
                + "；已把草稿写入第 1 章（status=draft），P1 未修，打开即可继续改"
            ).strip("；")
        except Exception as e:  # noqa: BLE001
            gen["seed_error"] = str(e)[:300]
    gen["bootstrap"] = {
        "title": core.get("title"),
        "logline": core.get("logline"),
        "model": r1.get("model"),
        "world_model": r2.get("model"),
        "card_model": r3.get("model"),
        "files": sorted(core_files) + sorted(world_files) + sorted(card_files),
        "world_graph": "canon/世界观图谱.json",
        "world_graph_counts": graph.get("assessment", {}).get("counts"),
        "chapter_title": card.get("chapter_title"),
        "chapter_card": "outlines/02_章纲卡/第01章.md",
        "assets_sync": assets_sync,
    }
    return gen
