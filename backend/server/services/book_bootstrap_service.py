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
from server.prompting.style_library import find_style, read_style_contract, render_style_contract
from server.services import llm_service
from server.services import node_contract as nc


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
    # 2026-12-09 补：时间线原由 canon_sync 在「写到章节」时才生成，
    # 导致第一章开书写手拿不到 clock（production.py 读 canon/clock.md 标 optional 静默变「（无）」）。
    ("时间线", "clock_md"),
    # 2026-12-09 加：价目表与道具清单独立成篇（缺口 #9）
    ("价目与道具", "price_md"),
)

# ---------- 故事线（2026-12-09 新增，对标马良 51 份节点）----------
# 落盘：canon/故事线/<线名>/NN-<标题>.md（每节点一文件，frontmatter 8 字段）
# 加一份 _故事线.md 总表（读者契约 + 毒点 + 节点清单）。
_STORY_LINES = ("主线", "关系线A", "关系线B", "悬疑线")
_STORY_REQUIRED = ("planned_chapter", "role", "reader_waiting", "choice_and_cost",
                   "before_after", "scene", "touches")
_STORY_ROLES = ("预告", "铺垫", "小兑现", "大兑现")


def _parse_storyline_text(text: str) -> dict[str, list[dict]]:
    """解析故事线四块文本，返回 {线名: [节点 dict, ...]}。

    格式（见 prompts/book_storyline.md）：
        <<<主线>>>
        ### 主线/01｜标题
        - planned_chapter: 1
        - role: 预告
        ...
    """
    t = (text or "").split("<<<END>>>")[0]
    blocks: dict[str, list[dict]] = {}

    # 按 <<<线名>>> 切块
    pat = re.compile(r"<<<\s*(" + "|".join(_STORY_LINES) + r")\s*>>>")
    hits = list(pat.finditer(t))
    if not hits:
        raise ValueError("故事线输出没有块分隔符（应为 <<<主线>>> … <<<END>>>）")

    for i, m in enumerate(hits):
        line = m.group(1)
        end = hits[i + 1].start() if i + 1 < len(hits) else len(t)
        body = t[m.end():end]

        # 每个 ### 节点一个 dict
        nodes: list[dict] = []
        node_hits = list(re.finditer(r"^###\s*([^\n｜|]+)[｜|]([^\n]+)$", body, re.M))
        for j, nm in enumerate(node_hits):
            nend = node_hits[j + 1].start() if j + 1 < len(node_hits) else len(body)
            seg = body[nm.end():nend]
            node = {
                "id": nm.group(1).strip(),
                "title": nm.group(2).strip(),
                "line": line,
            }
            # 抓 - key: value（逐行扫，不用跨行正则，避免空值时把下一行吞进来）
            for raw_line in seg.splitlines():
                lm = re.match(r"^\s*-\s*([a-z_]+)\s*[:：]\s*(.*)$", raw_line)
                if lm:
                    node[lm.group(1)] = lm.group(2).strip()
                else:
                    # 空值行的续行（模型偶尔换行写），拼回上一个 key
                    cont = raw_line.strip()
                    if cont and node and not cont.startswith(("#", "-", "|")):
                        last_key = next(reversed(node), None)
                        if last_key and last_key not in ("id", "title", "line") and node.get(last_key):
                            node[last_key] = node[last_key] + " " + cont
            nodes.append(node)

        if nodes:
            blocks[line] = nodes

    if not blocks:
        raise ValueError("故事线输出没有解析出任何节点（检查 ### 节点标题格式）")
    return blocks


def _check_storyline(blocks: dict[str, list[dict]]) -> None:
    """校验故事线节点：字段齐、章号为正、role 合法、主线不超 8 个。"""
    total = 0
    for line, nodes in blocks.items():
        for n in nodes:
            total += 1
            missing = [k for k in _STORY_REQUIRED if not str(n.get(k) or "").strip()]
            if missing:
                raise ValueError(f"{line} 节点「{n.get('title')}」缺字段：{', '.join(missing)}")
            try:
                ch = int(str(n.get("planned_chapter") or "").strip())
            except ValueError:
                raise ValueError(f"{line} 节点「{n.get('title')}」planned_chapter 不是整数")
            if ch < 1:
                raise ValueError(f"{line} 节点「{n.get('title')}」planned_chapter 必须 ≥1")
            if n.get("role") not in _STORY_ROLES:
                raise ValueError(
                    f"{line} 节点「{n.get('title')}」role 非法：{n.get('role')}（只能 {'/'.join(_STORY_ROLES)}）")
            # 代价不许写空话
            cost = str(n.get("choice_and_cost") or "")
            if len(cost) < 8:
                raise ValueError(f"{line} 节点「{n.get('title')}」choice_and_cost 太短，必须写清具体代价")

    if total < 8:
        raise ValueError(f"故事线节点太少（{total} 个），至少要 8 个")
    main_n = len(blocks.get("主线") or [])
    if main_n > 8:
        raise ValueError(f"主线节点 {main_n} 个，超过上限 8（卷一 40 章会变流水账）")
    if main_n < 4:
        raise ValueError(f"主线节点只有 {main_n} 个，至少要 4 个")


def _storyline_markdown(blocks: dict[str, list[dict]]) -> str:
    """把节点渲染成给人看的 markdown（也用于 prompt 注入）。"""
    lines = ["# 故事线节点（第 1 卷）", ""]
    order = sorted(blocks.items(), key=lambda kv: min(
        int(n.get("planned_chapter") or 999) for n in kv[1]))
    for line, nodes in order:
        lines.append(f"## {line}（{len(nodes)} 个节点）")
        lines.append("")
        for n in sorted(nodes, key=lambda x: int(x.get("planned_chapter") or 999)):
            lines.append(f"### {n.get('id')}｜{n.get('title')}（第 {n.get('planned_chapter')} 章）")
            lines.append(f"- **作用**：{n.get('role')}" + (f"　兑现：{n.get('pays_off')}" if n.get("pays_off") else ""))
            lines.append(f"- **读者此刻在等**：{n.get('reader_waiting')}")
            lines.append(f"- **选择与代价**：{n.get('choice_and_cost')}")
            lines.append(f"- **之前→之后**：{n.get('before_after')}")
            lines.append(f"- **读者看到的那一场**：{n.get('scene')}")
            lines.append(f"- **牵动**：{n.get('touches')}")
            lines.append("")
    return "\n".join(lines)


def write_storyline(book: Book, blocks: dict[str, list[dict]]) -> dict[str, str]:
    """落盘：每节点一文件 + 一份总表。返回 {相对路径: 内容}。"""
    root = Path(book.content_root)
    files: dict[str, str] = {}
    for line, nodes in blocks.items():
        for n in nodes:
            num = re.sub(r"[^0-9]", "", str(n.get("id") or "")) or "00"
            safe_title = re.sub(r'[\\/:*?"<>|]', "_", str(n.get("title") or "节点"))
            rel = f"canon/故事线/{line}/{num.zfill(2)}-{safe_title}.md"
            fm = [
                "---",
                f"line: {line}",
                f"id: {n.get('id')}",
                f"title: {n.get('title')}",
                f"planned_chapter: {n.get('planned_chapter')}",
                f"role: {n.get('role')}",
                f"pays_off: {n.get('pays_off') or ''}",
                f"touches: {n.get('touches')}",
                "---",
                "",
                f"## 读者此刻在等",
                str(n.get("reader_waiting")),
                "",
                f"## 选择与代价",
                str(n.get("choice_and_cost")),
                "",
                f"## 之前→之后",
                str(n.get("before_after")),
                "",
                f"## 读者看到的那一场",
                str(n.get("scene")),
                "",
            ]
            files[rel] = "\n".join(fm)
    files["canon/故事线/_故事线.md"] = _storyline_markdown(blocks)
    for rel, text in files.items():
        if not text.strip():
            raise ValueError(f"故事线文件为空：{rel}")
        _write_verified(root / rel, text)
    return files


# ---------- 信息悬念地图（2026-12-09 新增，对标马良 30 条 × 6 字段）----------
def _parse_suspense_text(text: str) -> dict[str, str]:
    """解析悬念地图四块：信息表 / 倒叙用法 / 读者的钟 / 阶段扣留清单。"""
    t = (text or "").split("<<<END>>>")[0]
    pat = re.compile(r"<<<\s*(信息表|倒叙用法|读者的钟|阶段扣留清单)\s*>>>")
    hits = list(pat.finditer(t))
    if not hits:
        raise ValueError("悬念地图没有块分隔符（应为 <<<信息表>>> … <<<END>>>）")
    out: dict[str, str] = {}
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(t)
        out[m.group(1)] = t[m.end():end].strip()

    missing = [k for k in ("信息表", "倒叙用法", "读者的钟", "阶段扣留清单") if not out.get(k)]
    if missing:
        raise ValueError(f"悬念地图缺块：{', '.join(missing)}")
    return out


def _check_suspense(pkg: dict[str, str]) -> None:
    """校验悬念地图：信息表行数、字段数、reader_gap 不为空。"""
    table = pkg["信息表"]
    rows = [ln for ln in table.splitlines()
            if ln.strip().startswith("|") and "---" not in ln]
    # 去掉表头
    data_rows = rows[1:] if rows and "id" in rows[0].lower() else rows
    data_rows = [r for r in data_rows if r.strip().strip("|").strip()]
    if len(data_rows) < 6:
        raise ValueError(f"信息表只有 {len(data_rows)} 条，至少要 6 条")
    if len(data_rows) > 20:
        raise ValueError(f"信息表有 {len(data_rows)} 条，超过 20 条（一卷塞不下）")

    for i, r in enumerate(data_rows, 1):
        cells = [c.strip() for c in r.strip().strip("|").split("|")]
        if len(cells) < 7:
            raise ValueError(f"信息表第 {i} 行只有 {len(cells)} 列，需要 7 列（id + 6 字段）")
        # reader_gap 是第 4 列
        if not cells[3] or cells[3] in ("—", "-", "空"):
            raise ValueError(f"信息表第 {i} 行 reader_gap 为空——必须写清「读者知道到哪、还差哪一环」")
        # forces_action 是第 6 列，必须有人名感（长度≥6）
        if len(cells[5]) < 6:
            raise ValueError(f"信息表第 {i} 行 forces_action 太短——必须写清谁因此改变了什么决定")


def write_suspense(book: Book, pkg: dict[str, str]) -> dict[str, str]:
    """落盘 canon/信息悬念地图.md。"""
    root = Path(book.content_root)
    parts = [
        "# 信息悬念地图（第 1 卷）",
        "",
        "> 只登记会改变局势、认知、选择、后果、关系或线索方向的信息。日常信息不入表。",
        "",
        "## 一、信息表",
        "",
        pkg["信息表"],
        "",
        "## 二、倒叙用法",
        "",
        pkg["倒叙用法"],
        "",
        "## 三、读者的钟",
        "",
        pkg["读者的钟"],
        "",
        "## 四、阶段扣留清单",
        "",
        pkg["阶段扣留清单"],
        "",
    ]
    text = "\n".join(parts)
    _write_verified(root / "canon" / "信息悬念地图.md", text)
    return {"canon/信息悬念地图.md": text}


def _parse_world_text(text: str) -> dict:
    """解析六块纯文本世界观（2026-12-09 起含时间线）。

    为什么不用 JSON：五块合计 3000+ 汉字，JSON 要求把换行转义成 \\n，
    模型在长文本里极易漏转义 → 整份解析失败。分隔符格式没有转义问题，
    且截断时能看出缺哪一块。
    """
    t = (text or "").split("<<<END>>>")[0]
    pat = re.compile(r"<<<\s*(世界观设定|口径表|总纲|卷纲|卷弧|时间线|价目与道具)\s*>>>")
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

    # clock_md 可选：老书重跑时旧 JSON 没有这一块，不许因此炸掉整次开书。
    # 新书（v3 模板）强制产出；缺失时退回 canon_sync 的章节级生成。
    pkg.setdefault("clock_md", "")
    if pkg.get("clock_md"):
        _check_sections(pkg["clock_md"], ("## 故事起点", "## 已知信息边界"), "时间线")
    # price_md 同 clock_md：可选（老书重跑没有这一块），新书必须有
    pkg.setdefault("price_md", "")
    if pkg.get("price_md"):
        _check_sections(pkg["price_md"], ("## 一、价目表", "## 二、道具清单"), "价目与道具")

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
    # 关系可以连接“势力”或“派系”：模型常把行会/家族写进 factions，再把它们用作
    # relations 的 source/target；以前只认 forces，会把合法图谱判死。
    relation_names = force_names | faction_names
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
        if _text(x.get("source")) and _text(x.get("source")) not in relation_names:
            problems.append(f"relations[{i}].source「{x.get('source')}」不在 forces/factions 里")
        if _text(x.get("target")) and _text(x.get("target")) not in relation_names:
            problems.append(f"relations[{i}].target「{x.get('target')}」不在 forces/factions 里")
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


_CARD_REQUIRED = (
    "## 一、章节作用",
    "## 二、章节梗概",
    "## 三、场景拍",
    "## 四、给写手的硬规则",
    "## 五、章末钩子",
    "## 六、本章起讫状态",
    "## 七、独立成章的依据",
    "## 八、厚写与压缩安排",
    "## 九、本章情绪任务",
    "## 十、章尾收尾",
    "## 十一、章尾承诺与信息缺口",
    "## 十二、信息边界",
)


def _section_body(md: str, heading: str) -> str:
    """取一个二级标题下的正文；到下一个二级标题为止。"""
    start = md.find(heading)
    if start < 0:
        return ""
    start += len(heading)
    end = md.find("\n## ", start)
    if end < 0:
        end = len(md)
    return md[start:end].strip()


def _normalize_card(raw: dict, core: dict) -> dict:
    pkg = dict(raw or {})
    _pick(pkg, "chapter_card_md", ("chapter_card_md", "chapter_card", "card"))

    card = _require(pkg, "chapter_card_md")
    if not card.lstrip().startswith("# 章纲卡"):
        card = "# 章纲卡 · 第01章\n\n" + card
    missing = [s for s in _CARD_REQUIRED if s not in card]
    if missing:
        raise ValueError("章纲卡缺结构：" + "、".join(missing))
    empty = [s for s in _CARD_REQUIRED if not _section_body(card, s)]
    if empty:
        raise ValueError("章纲卡有空节：" + "、".join(empty))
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
            # 2026-12-09：book_cast 新增的四项深度字段必须落盘；
            # 否则只有第 1 章能看到，第 2 章起从 characters.json 读回时全丢。
            "want_deep": _text(c.get("want_deep")),
            "believes_wrong": _text(c.get("believes_wrong")),
            "weakness_bait": _text(c.get("weakness_bait")),
            "tension": _text(c.get("tension")),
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
                  f"- 禁：{_text(c.get('syntax_ban')) or '（待补）'}",
                  f"- 深层想要：{_text(c.get('want_deep')) or '（待补）'}",
                  f"- 错误相信：{_text(c.get('believes_wrong')) or '（待补）'}",
                  f"- 弱点诱饵：{_text(c.get('weakness_bait')) or '（待补）'}",
                  f"- 关系张力：{_text(c.get('tension')) or '（待补）'}", ""]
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
    matched = find_style(book.style)
    data = {
        "name": book.name,
        "genre": book.genre,
        "style": book.style,
        "style_template": matched["id"] if matched else "custom",
        "style_template_name": matched["name"] if matched else (book.style or "自定义"),
        "style_contract": "bible/风格范式.md",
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
        "bible/风格范式.md": render_style_contract(book.style),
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

    # 2026-12-09 修正：这里的章节是 `status=draft`、质检未过、未采纳。
    # 不能再 build_archive：archive_build_service 按目录扫所有 `chapters/第*.md`，
    # 会把未审稿当“已发生”，下一章就会继承错误的人物状态/数值/时间线。
    # 只有 adopt_draft 采纳后才建档案；草稿阶段先跳过。
    return {"rel_path": rel, "words": words, "status": "draft",
            "archive": {"ok": False, "skipped": "draft 未采纳，不建档案"}}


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
    # 2026-12-09 补：第 1 章写手必须有 clock，否则 production.py 的
    # 「时间线与信息差」块静默变「（无）」，读者手里的钟就没了。
    # 老书（旧 JSON 无此块）跳过，仍由 canon_sync 在写章节时补。
    if (world.get("clock_md") or "").strip():
        files["canon/clock.md"] = world["clock_md"]
    # 2026-12-09 加：价目与道具独立成篇（缺口 #9）
    if (world.get("price_md") or "").strip():
        files["canon/价目与道具.md"] = world["price_md"]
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
    """第 2 章以后只追加新伏笔，不覆盖已有 `伏笔.md`（人源）。

    仅用于旧书（还没有五段式 `伏笔.json`）。新书一律走
    `_append_card_foreshadows()`，不能把简单伏笔混进五段式人源。
    """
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


def _has_five_stage_foreshadow(root: Path) -> bool:
    p = root / "canon" / "伏笔.json"
    if not p.is_file():
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool(isinstance(data, dict) and data.get("foreshadows"))


def _append_card_foreshadows(root: Path, card: dict, chapter: int) -> dict[str, str]:
    """新书后续章的简单伏笔落到单独文件，不污染五段式 `伏笔.md`。"""
    items = [f for f in (card.get("foreshadows") or []) if isinstance(f, dict)]
    if not items:
        return {}
    p = root / "canon" / "章纲追加伏笔.md"
    header = ("# 章纲追加伏笔\n\n"
              "> 来自章纲卡的简单伏笔，尚未转成五段式；`canon/伏笔.md` 的五段式真源不被覆盖。\n")
    text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else header
    if not text.strip():
        text = header
    existing_ids = [int(m.group(1)) for m in re.finditer(r"(?m)^\s*[-*]\s*C(\d+)\b", text)]
    next_id = (max(existing_ids) if existing_ids else 0) + 1
    added: list[str] = []
    for f in items:
        content = _text(f.get("content"))
        if not content or content in text:
            continue
        ctype = _text(f.get("type")) or "single_beat"
        added.append(
            f"- C{next_id:03d}｜{content}｜类型：{ctype}｜埋设：第{chapter}章｜状态：待回收｜回收：待定"
        )
        next_id += 1
    if not added:
        return {}
    if not text.endswith("\n"):
        text += "\n"
    text += "\n".join(added) + "\n"
    _write_verified(p, text)
    return {"canon/章纲追加伏笔.md": text}


# ---------- 伏笔五段式（2026-12-09 新增，对标马良 4 条伏笔的五段结构）----------
_FORESHADOW_REQUIRED = ("plant", "use", "recover", "reader_feel", "discipline")


def _parse_foreshadow_text(text: str) -> dict[str, Any]:
    """解析伏笔五段式：{items: [...], no_plant: "..."}。"""
    t = (text or "").split("<<<END>>>")[0]
    i = t.find("<<<伏笔列表>>>")
    j = t.find("<<<不许埋伏>>>")
    if i < 0:
        raise ValueError("伏笔输出缺 <<<伏笔列表>>> 块")
    body = t[i + len("<<<伏笔列表>>>"):(j if j > 0 else len(t))]
    no_plant = t[j + len("<<<不许埋伏>>>"):].strip() if j > 0 else ""

    items: list[dict] = []
    heads = list(re.finditer(r"^###\s*(F\d+)[｜|]([^\n]+)$", body, re.M))
    if not heads:
        raise ValueError("伏笔列表里没有 ### F00N｜名称 形式的条目")
    for k, hm in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(body)
        seg = body[hm.end():end]
        item = {"id": hm.group(1).strip(), "name": hm.group(2).strip()}
        for raw in seg.splitlines():
            lm = re.match(r"^\s*-\s*([a-z_]+)\s*[:：]\s*(.*)$", raw)
            if lm:
                item[lm.group(1)] = lm.group(2).strip()
            else:
                cont = raw.strip()
                if cont and item and not cont.startswith(("#", "-", "|")):
                    last = next(reversed(item), None)
                    if last and last not in ("id", "name") and item.get(last):
                        item[last] = item[last] + " " + cont
        items.append(item)
    return {"items": items, "no_plant": no_plant}


def _check_foreshadow(pkg: dict[str, Any]) -> None:
    """校验伏笔：段齐、use 至少 2 处、recover/reader_feel/discipline 有实质内容、条数 1-6。"""
    items = pkg.get("items") or []
    if not items:
        raise ValueError("伏笔列表为空")
    if len(items) > 6:
        raise ValueError(f"伏笔 {len(items)} 条，超过上限 6（卷一 40 章记不住更多）")

    for it in items:
        nm = f"{it.get('id')}｜{it.get('name')}"
        missing = [k for k in _FORESHADOW_REQUIRED if not str(it.get(k) or "").strip()]
        if missing:
            raise ValueError(f"伏笔「{nm}」缺段：{', '.join(missing)}")
        # use 至少两处（用 ｜ 或 换行分隔）
        use = str(it.get("use") or "")
        segs = [x for x in re.split(r"[｜|]", use) if x.strip()]
        if len(segs) < 2:
            raise ValueError(f"伏笔「{nm}」的 use 只有 1 处，至少要 2 处且作用不同")
        # recover 要写出揭什么（长度≥20）
        if len(str(it.get("recover") or "")) < 20:
            raise ValueError(f"伏笔「{nm}」的 recover 太短，必须写清揭的是什么")
        # reader_feel 要写读者回头想起什么
        rf = str(it.get("reader_feel") or "")
        if len(rf) < 15:
            raise ValueError(f"伏笔「{nm}」的 reader_feel 太短，必须写清读者会回头想起哪一段")
        # discipline 必须有"不许"
        dc = str(it.get("discipline") or "")
        if "不许" not in dc and "不得" not in dc and "禁止" not in dc:
            raise ValueError(f"伏笔「{nm}」的 discipline 必须包含「不许/不得/禁止」这类禁令")


def write_foreshadow(book: Book, pkg: dict[str, Any]) -> dict[str, str]:
    """落盘 canon/伏笔.md（五段式全文，人读+机器可解析）+ canon/伏笔.json（结构化，供装配）。"""
    root = Path(book.content_root)
    items = pkg["items"]

    md = ["# 伏笔（第 1 卷·五段式）", "",
          "> 每条伏笔五段：埋在哪 / 用在哪儿 / 回收在哪 / 回收时读者会怎样 / 写作纪律。", ""]
    for it in items:
        md += [
            f"## {it.get('id')}｜{it.get('name')}",
            "",
            f"### 埋在哪",
            str(it.get("plant")),
            "",
            f"### 用在哪儿",
            str(it.get("use")).replace("｜", "\n- "),
            "",
            f"### 回收在哪",
            str(it.get("recover")),
            "",
            f"### 回收时读者会怎样",
            str(it.get("reader_feel")),
            "",
            f"### 写作纪律",
            str(it.get("discipline")),
            "",
        ]
    if pkg.get("no_plant"):
        md += ["## 不许埋伏的说明", "", pkg["no_plant"], ""]
    text = "\n".join(md)
    _write_verified(root / "canon" / "伏笔.md", text)

    # 结构化 json：给装配层用（保留五段，不再只有 planted/recover 两个数）
    rows = []
    for it in items:
        plant = str(it.get("plant") or "")
        m = re.search(r"第\s*(\d+)\s*章", plant)
        rec = str(it.get("recover") or "")
        m2 = re.search(r"第\s*(\d+)\s*章", rec)
        rows.append({
            "id": it.get("id"),
            "name": it.get("name"),
            "planted_chapter": int(m.group(1)) if m else 0,
            "planned_recover_chapter": int(m2.group(1)) if m2 else 0,
            "plant": plant,
            "use": str(it.get("use") or ""),
            "recover": rec,
            "reader_feel": str(it.get("reader_feel") or ""),
            "discipline": str(it.get("discipline") or ""),
            "type": "five_stage",
            "status": "待埋",
        })
    js = json.dumps({"foreshadows": rows, "no_plant": pkg.get("no_plant") or ""},
                    ensure_ascii=False, indent=2)
    _write_verified(root / "canon" / "伏笔.json", js)
    return {"canon/伏笔.md": text, "canon/伏笔.json": js}


def foreshadow_for_chapter(book: Book, chapter: int) -> str:
    """给装配用：取「本章前后相关」的伏笔五段（埋章或收章在本章 ±3 内）。"""
    root = Path(book.content_root)
    extra = ""
    extra_p = root / "canon" / "章纲追加伏笔.md"
    if extra_p.is_file():
        extra = extra_p.read_text(encoding="utf-8", errors="replace").strip()

    p = root / "canon" / "伏笔.json"
    if not p.is_file():
        return extra
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return extra
    rows = data.get("foreshadows") or []
    picked = []
    for r in rows:
        pc = int(r.get("planted_chapter") or 0)
        rc = int(r.get("planned_recover_chapter") or 0)
        if (pc and abs(pc - chapter) <= 3) or (rc and abs(rc - chapter) <= 3) or (not pc and not rc):
            picked.append(r)
    out: list[str] = []
    if picked:
        out.append("## 本章相关伏笔（五段式，五段都要守）")
        for r in picked:
            out += [
                f"### {r.get('id')}｜{r.get('name')}",
                f"- **埋在哪**：{r.get('plant')}",
                f"- **用在哪儿**：{r.get('use')}",
                f"- **回收在哪**：{r.get('recover')}",
                f"- **回收时读者会怎样**：{r.get('reader_feel')}",
                f"- **写作纪律**：{r.get('discipline')}",
                "",
            ]
    if extra:
        out += ["## 章纲追加伏笔（尚未转五段式，按卡执行）", extra, ""]
    return "\n".join(out).strip()



def write_card(book: Book, card: dict, chapter: int = 1) -> dict[str, str]:
    """写第 N 章章纲卡 + 出场表。

    第 1 章只有在旧书（没有五段式 `伏笔.json`）时才写伏笔文件；
    新书已有五段式真源，章纲卡的简单伏笔不能覆盖 `canon/伏笔.md`。
    后续章同理：新书追加到 `canon/章纲追加伏笔.md`，旧书才走旧格式追加。
    """
    root = Path(book.content_root)
    files: dict[str, str] = {
        f"outlines/02_章纲卡/第{chapter:02d}章.md": _require(card, "chapter_card_md"),
        f"canon/chapter_cast_第{chapter:02d}章.md": _cast_md(card),
    }
    if chapter == 1:
        if not _has_five_stage_foreshadow(root):
            files["canon/foreshadow.json"] = _foreshadow_json(card)
            files["canon/伏笔.md"] = _foreshadow_md(card)
    else:
        if _has_five_stage_foreshadow(root):
            files.update(_append_card_foreshadows(root, card, chapter))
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
        qc_model = await llm_service.resolve_model_for_role(user.id, "qc")

        # 2026-12-09 加：节点执行器（记录/评审/产出校验），已抽到 node_runner.py
        # 抽出原因：run() 原已 520+ 行，超过 E1 阈值；这三件事与业务流程无关，是横切关注点。
        from server.services.node_runner import NodeRunner

        _runner = NodeRunner(
            book_id=book_id, hooks=hooks, qc_model=qc_model,
            chat=llm_service._chat, get_prompt=get_prompt,
            cancel_check=hooks.cancelled,
        )
        _record = _runner.record
        _check_outputs = _runner.check_outputs
        _review_node = _runner.review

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

        # 核心卡之后、角色卡之前：风格范式还没落盘，但同一份模板可以先用；
        # 写盘后 `write_core` 会把同一份写到 bible/风格范式.md，后续节点从这里读回。
        style_contract = render_style_contract(book.style or "")

        # 核心卡与角色卡拆成两次短调用：单次 JSON 越长，越容易在 characters 中途截断。
        hooks.progress("bootstrap", 12, "核心已定；生成角色声纹与第 1 章种子…")
        cast_prompt = get_prompt("book_cast").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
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
            _check_outputs("core", list(core_files))
            _record("core", True, list(core_files),
                    summary=f"书名《{core.get('title')}》；主角 {str((core.get('protagonist') or {}).get('name') or '')}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡写盘失败：{e}"}

        style_contract = read_style_contract(book.content_root) or style_contract
        hooks.progress("world", 20, "核心卡已落盘；生成世界观、口径表与第 1 卷卷纲…")
        hooks.checkpoint({"stage": "world", "book_id": book_id, "files": sorted(core_files)})

        world_prompt = get_prompt("book_world").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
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
            # 2026-12-09 改：图谱不合格不再整体失败。
            # 六块书级材料（世界观/口径表/总纲/卷纲/卷弧/时间线）已经生成成功，
            # 那是这次开书最贵的一次调用产物；图谱是可后补的（canon_sync / outline_roll 都会碰），
            # 六块是不可再生的。降级策略：保存六块，图谱留空，把失败原因落盘备查。
            _save_raw(book, "world_graph_fail", f"世界图谱未合格：{e}")
            graph = {}
            hooks.progress("world", 26, f"世界图谱未合格，已保留六块书级材料；图谱待补（{str(e)[:60]}）")

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（世界观写盘前）"}
        try:
            world_files = write_world(book, world, graph)
            _check_outputs("world", list(world_files))
            _record("world", True, list(world_files),
                    summary=f"七块书级材料；图谱 {'有' if graph else '降级（无图谱）'}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"世界观写盘失败：{e}"}

        # ---------- 故事线 + 信息悬念地图（2026-12-09 新增）----------
        # 位置：world 落盘之后、章纲卡之前。理由：章纲卡要引用故事线节点，
        # 而故事线又要靠卷纲弧表定位章号。
        hooks.progress("storyline", 30, "书级材料已落盘；生成故事线节点…")

        def _call_txt(prompt_id: str, **kw) -> str:
            """跑一次模型拿纯文本；失败重试 1 次。"""
            last = ""
            for attempt in (1, 2):
                pr = get_prompt(prompt_id).render(**kw)
                rr = llm_service._chat("writer", [{"role": "user", "content": pr}],
                                       max_tokens=8000, timeout=300,
                                       model=writer_model, cancel_check=hooks.cancelled)
                if rr.get("ok") and (rr.get("text") or "").strip():
                    return rr.get("text") or ""
                last = str(rr.get("error") or "模型返回空")
            raise ValueError(f"{prompt_id} 模型调用失败：{last}")

        story_md = ""
        try:
            raw_story = _call_txt(
                "book_storyline",
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                arc=world["arc_md"],
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
                chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
            )
            story_blocks = _parse_storyline_text(raw_story)
            _check_storyline(story_blocks)
            story_files = write_storyline(book, story_blocks)
            final_story_blocks = story_blocks
            _check_outputs("storyline", list(story_files))
            _record("storyline", True, list(story_files),
                    summary=f"{sum(len(v) for v in story_blocks.values())} 个节点")

            # 2026-12-09 加：故事线评审（对标马良「故事线评审」节点）
            # 注意：这里必须现场生成评审内容——story_md 在 try 块末尾才赋值，
            # 早调用会传空字符串（2026-12-09 实跑踩过：评审报"提交内容为空"）。
            _rv = _review_node("storyline", "故事线节点",
                               _storyline_markdown(story_blocks), attempt=1)
            if _rv.get("exit") == "修改":
                hooks.progress("storyline", 30, f"故事线评审退回，重做一次：{str(_rv.get('summary'))[:50]}")
                raw_story2 = _call_txt(
                    "book_storyline",
                    name=book.name, genre=book.genre or "（未指定）", style=book.style or "（未指定）",
                    premise=premise or core["chapter_seed"]["opening_event"],
                    worldview=world["worldview_md"], volume=world["volume_md"], arc=world["arc_md"],
                    characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
                    chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
                )
                sb2 = _parse_storyline_text(raw_story2)
                _check_storyline(sb2)
                story_files = write_storyline(book, sb2)
                final_story_blocks = sb2
                n_story2 = sum(len(v) for v in sb2.values())
                _record("storyline", True, list(story_files),
                        summary=f"评审退回后重做：{n_story2} 个节点", attempt=2)
                # 重做稿也要过评审；attempt=2 时 parse_review 会强制改判通过，
                # 避免评审-重做无限循环，同时把二次评审写进节点链。
                _rv2 = _review_node("storyline", "故事线节点",
                                    _storyline_markdown(sb2), attempt=2)
                if _rv2.get("exit") == "修改":
                    hooks.progress("storyline", 30,
                                   f"故事线二次评审仍退回，按重做稿继续：{str(_rv2.get('summary'))[:50]}")
            story_md = _storyline_markdown(final_story_blocks)
            n_story = sum(len(v) for v in final_story_blocks.values())
        except Exception as e:  # noqa: BLE001
            # 故事线失败不阻断开书（同图谱降级策略）：留 raw 备查，继续往下走。
            _save_raw(book, "storyline_fail", str(e))
            story_files = {}
            n_story = 0
            hooks.progress("storyline", 30, f"故事线未合格，已跳过（{str(e)[:60]}）")

        hooks.progress("suspense", 31, f"故事线 {n_story} 个节点；生成信息悬念地图…")
        try:
            raw_susp = _call_txt(
                "book_suspense",
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                storyline=story_md or "（故事线缺失，按卷纲弧表自行排章）",
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            )
            susp_pkg = _parse_suspense_text(raw_susp)
            _check_suspense(susp_pkg)
            susp_files = write_suspense(book, susp_pkg)
            _check_outputs("suspense", list(susp_files))
            _record("suspense", True, list(susp_files), summary="信息悬念地图四块齐")
            susp_md = (Path(book.content_root) / "canon" / "信息悬念地图.md").read_text(encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            _save_raw(book, "suspense_fail", str(e))
            susp_files = {}
            susp_md = ""
            hooks.progress("suspense", 31, f"悬念地图未合格，已跳过（{str(e)[:60]}）")

        # ---------- 伏笔五段式（2026-12-09 新增）----------
        # 依赖故事线 + 悬念地图（知道哪些必须扣留，才知道伏笔能埋多深）。
        hooks.progress("foreshadow", 31, "生成伏笔五段式…")
        try:
            raw_fore = _call_txt(
                "book_foreshadow",
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                storyline=story_md or "（故事线缺失）",
                suspense_map=susp_md or "（悬念地图缺失）",
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            )
            fore_pkg = _parse_foreshadow_text(raw_fore)
            _check_foreshadow(fore_pkg)
            fore_files = write_foreshadow(book, fore_pkg)
            _check_outputs("foreshadow", list(fore_files))
            _record("foreshadow", True, list(fore_files),
                    summary=f"{len(fore_pkg['items'])} 条五段式伏笔")
            n_fore = len(fore_pkg["items"])
        except Exception as e:  # noqa: BLE001
            _save_raw(book, "foreshadow_fail", str(e))
            fore_files = {}
            n_fore = 0
            hooks.progress("foreshadow", 31, f"伏笔五段式未合格，已跳过（{str(e)[:60]}）")

        hooks.progress("plan", 32, "书级材料已落盘；生成第 1 章章纲卡…")
        hooks.checkpoint({"stage": "plan", "book_id": book_id,
                          "files": sorted(core_files) + sorted(world_files)
                          + sorted(story_files) + sorted(susp_files) + sorted(fore_files)})

        card_prompt = get_prompt("chapter_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=read_style_contract(book.content_root) or "（本书风格范式未提供；按风格名执行）",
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
            _check_outputs("card", list(card_files))
            _record("card", True, list(card_files),
                    summary=f"第 1 章《{card.get('chapter_title')}》")

            # 2026-12-09 加：章纲卡评审（12 维度是否真的写了、能不能照着写）
            _card_txt = str(card.get("chapter_card_md") or "")
            _rv2 = _review_node("card", "第 1 章章纲卡", _card_txt, attempt=1)
            if _rv2.get("exit") == "修改":
                hooks.progress("card", 42, f"章纲卡评审退回（草稿已落盘，继续生成正文）：{str(_rv2.get('summary'))[:46]}")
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
    # 2026-12-09 加：draft / commit 两个节点也要留痕（它们由 _async_generate 内部完成）
    try:
        _record("draft", bool(gen.get("draft")), [str(gen.get("draft") or "")],
                summary=f"草稿 {gen.get('words') or '?'} 字；质检 {'过' if gen.get('check_pass') else '未过'}")
        _record("commit", bool(gen.get("chapter_written") or gen.get("seeded_draft")),
                ["chapters/第01章.md"],
                summary=("已采纳第 1 章" if gen.get("chapter_written")
                         else "草稿已落盘（P1 未过，未采纳）" if gen.get("seeded_draft")
                         else "未写入"))
    except Exception:  # noqa: BLE001
        pass

    gen["bootstrap"] = {
        # 2026-12-09 加：节点链报告（对标马良 9 agent 的 session + 交接摘要）
        "node_chain": _runner.report(),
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
