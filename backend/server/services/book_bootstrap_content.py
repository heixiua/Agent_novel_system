"""一键开书的书级材料生成：核心卡 / 世界观图谱 / 故事线 / 伏笔 / 章纲卡。

从 book_bootstrap_service.py 拆出（2026-12-14 安全重构）。
这些函数只负责“模型输出 → 解析校验 → 确定性写盘”，不跑任务编排。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.models import Book, Chapter
from server.prompting.style_library import find_style, render_style_contract
from server.services import node_contract as nc
from server.services.structure_mode import (
    CARD_FIRST_HEADING_MINIMAL,
    MINIMAL_RULE_ANCHOR,
    is_minimal,
    normalize_structure,
)

def _rel_for_guard(path: Path) -> str:
    """从绝对/相对落盘路径里取书内相对路径（用于 node_contract 白名单校验）。"""
    parts = path.as_posix().split("/")
    for top in ("outlines", "canon", "bible", "chapters", "drafts"):
        if top in parts:
            idx = len(parts) - 1 - parts[::-1].index(top)
            return "/".join(parts[idx:])
    return path.name


def _write_verified(path: Path, text: str, node: str | None = None) -> None:
    """读回校验写盘；node 非空时先按 node_contract 白名单拒绝越界路径。"""
    if node:
        rel = _rel_for_guard(path)
        allowed, why = nc.check_write_allowed(node, rel)
        if not allowed:
            raise PermissionError(f"节点 {node} 写入被拒绝：{why}")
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


# 阶段28 附属资产（numbers 骨架 / voice_samples 兜底）拆到独立模块，避免超 1300 行硬阈值；
# 这里保留兼容别名，旧调用方/测试仍可从本模块导入。
from .book_bootstrap_assets import (
    VOICE_SAMPLE_TEMPLATES as _VOICE_SAMPLE_TEMPLATES,
    build_numbers_json as _numbers_json,
    normalize_voice_samples as _normalize_voice_samples,
    number_facts_from_text as _number_facts_from_text,
    voice_role_key as _voice_role_key,
    write_numbers_file as _write_numbers_file,
)


def write_numbers_skeleton(book: Book, world: dict | None, card: dict | None = None) -> dict[str, str]:
    """写/更新 canon/numbers.json，返回 {相对路径: 内容}。"""
    return _write_numbers_file(Path(book.content_root),
                               str(getattr(book, "name", "") or "未命名"),
                               world, card, _write_verified, node="world")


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
    for _i, _c in enumerate(pkg["characters"]):
        _role = _text(_c.get("role"))
        _is_prot = (_i == 0 and (_role in ("主角", "") or _text(_c.get("name")) == prot_name))
        _c["voice_samples"] = _normalize_voice_samples(_c.get("voice_samples"), _role, _is_prot)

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


_STORY_LINES = ("主线", "关系线A", "关系线B", "悬疑线")


_STORY_REQUIRED = ("planned_chapter", "role", "reader_waiting", "choice_and_cost",
                   "before_after", "scene", "touches")
# 阶段I：新生成路径追加「起因」「预计兑现（章+大小）」；旧调用/旧测试可不传 require_extended。
_STORY_REQUIRED_EXTENDED = _STORY_REQUIRED + ("origin", "expected_payoff")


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

        # 线级「读者主问题」：块头第一行，形如「读者主问题: ……？」
        # 解析后挂到每个节点上，便于校验与渲染；缺了由 _check_storyline 报。
        rq = ""
        rqm = re.search(r"^\s*读者主问题\s*[:：]\s*(.+)$", body, re.M)
        if rqm:
            rq = rqm.group(1).strip()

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
                "reader_question": rq,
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


def _check_storyline(blocks: dict[str, list[dict]], *, require_extended: bool = False) -> None:
    """校验故事线节点：字段齐、章号为正、role 合法、主线不超 16 个、
    每条线有「读者主问题」且为疑问句（既有手册四线结构，防止线散）。

    阶段I：`require_extended=True`（一键开书新生成路径）时，额外要求
    `origin`（起因）与 `expected_payoff`（第X章·小兑现/大兑现）。
    """
    required = _STORY_REQUIRED_EXTENDED if require_extended else _STORY_REQUIRED
    total = 0
    for line, nodes in blocks.items():
        # 线级「读者主问题」：每条线必须有一个，且以问号收尾
        rq = str(nodes[0].get("reader_question") or "").strip() if nodes else ""
        if not rq:
            raise ValueError(f"{line} 缺「读者主问题」（块头第一行写 `读者主问题: ……？`）")
        if not rq.endswith(("？", "?")):
            raise ValueError(f"{line}「读者主问题」必须是疑问句（以？结尾）：{rq}")
        for n in nodes:
            total += 1
            missing = [k for k in required if not str(n.get(k) or "").strip()]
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
            if require_extended and str(n.get("origin") or "").strip():
                if len(str(n.get("origin")).strip()) < 6:
                    raise ValueError(f"{line} 节点「{n.get('title')}」origin 太短，必须写清这件事怎么起头")
            if require_extended and str(n.get("expected_payoff") or "").strip():
                ep = str(n.get("expected_payoff")).strip()
                # 模型可能写 "第19章·大兑现" 或 "19章·大兑现"（实跑 2026-12-20 遇到省略「第」）；
                # 两种都接受，但只要出现「章」就必须能解析出数字且不早于 planned_chapter。
                m = re.search(r"(?:第\s*)?(\d+)\s*章", ep)
                if not m:
                    raise ValueError(f"{line} 节点「{n.get('title')}」expected_payoff 必须写 `第X章·小兑现/大兑现`：{ep}")
                if int(m.group(1)) < ch:
                    raise ValueError(
                        f"{line} 节点「{n.get('title')}」expected_payoff 章号 {m.group(1)} 早于 planned_chapter {ch}")
                if "大兑现" not in ep and "小兑现" not in ep:
                    raise ValueError(f"{line} 节点「{n.get('title')}」expected_payoff 必须标明大小兑现：{ep}")
            # 跨线牵动：touches 里的线名必须合法，且至少牵动一条别的线
            # （既有手册四线咬合的核心——节点只写自己那条线=线散，正是要防的）
            touches = [x.strip() for x in str(n.get("touches") or "").replace("，", ",").split(",") if x.strip()]
            bad = [x for x in touches if x not in _STORY_LINES]
            if bad:
                raise ValueError(f"{line} 节点「{n.get('title')}」touches 含非法线名：{bad}（只能 {'/'.join(_STORY_LINES)}）")
            # 阶段K（G-03）：touches 指向的线必须在 blocks 里真实存在（不能只写个合法名字但没有这条线）
            absent = [x for x in touches if not blocks.get(x)]
            if absent:
                raise ValueError(
                    f"{line} 节点「{n.get('title')}」touches 指向不存在的线：{absent}"
                    f"（实际存在的线：{'/'.join(blocks.keys()) or '无'}）")
            if touches and all(t == line for t in touches):
                raise ValueError(
                    f"{line} 节点「{n.get('title')}」touches 只写了自己这条线，失去跨线咬合意义；"
                    f"至少牵动一条别的线（如 {line}，关系线，悬疑线 组合）")

    # 阶段K（G-03）：四线齐全——主线/关系线A/关系线B/悬疑线 每条都必须有节点，缺线直接报错
    missing_lines = [ln for ln in _STORY_LINES if not blocks.get(ln)]
    if missing_lines:
        raise ValueError(
            f"故事线缺线：{'/'.join(missing_lines)}（四条线 {'/'.join(_STORY_LINES)} 都要有节点）")
    if total < 8:
        raise ValueError(f"故事线节点太少（{total} 个），至少要 8 个")
    main_n = len(blocks.get("主线") or [])
    if main_n > 16:
        raise ValueError(f"主线节点 {main_n} 个，超过上限 16（卷一上限）")
    if main_n < 4:
        raise ValueError(f"主线节点只有 {main_n} 个，至少要 4 个")


def _storyline_markdown(blocks: dict[str, list[dict]]) -> str:
    """把节点渲染成给人看的 markdown（也用于 prompt 注入）。"""
    lines = ["# 故事线节点（第 1 卷）", ""]
    order = sorted(blocks.items(), key=lambda kv: min(
        int(n.get("planned_chapter") or 999) for n in kv[1]))
    for line, nodes in order:
        lines.append(f"## {line}（{len(nodes)} 个节点）")
        rq = str(nodes[0].get("reader_question") or "").strip() if nodes else ""
        if rq:
            lines.append(f"> **读者主问题**：{rq}")
        lines.append("")
        for n in sorted(nodes, key=lambda x: int(x.get("planned_chapter") or 999)):
            lines.append(f"### {n.get('id')}｜{n.get('title')}（第 {n.get('planned_chapter')} 章）")
            lines.append(f"- **作用**：{n.get('role')}" + (f"　兑现：{n.get('pays_off')}" if n.get("pays_off") else ""))
            if n.get("origin"):
                lines.append(f"- **起因**：{n.get('origin')}")
            if n.get("expected_payoff"):
                lines.append(f"- **预计兑现**：{n.get('expected_payoff')}")
            lines.append(f"- **读者此刻在等**：{n.get('reader_waiting')}")
            lines.append(f"- **选择与代价**：{n.get('choice_and_cost')}")
            lines.append(f"- **之前→之后**：{n.get('before_after')}")
            lines.append(f"- **读者看到的那一场**：{n.get('scene')}")
            lines.append(f"- **牵动**：{n.get('touches')}")
            lines.append("")
    return "\n".join(lines)


class StorylineWriteResult(dict):
    """write_storyline 的返回：仍是 {相对路径: 内容}，另带 removed 列表。

    兼容旧调用（list(files)/in/迭代都只看文件路径）；removed 可用 `.removed`
    或 `["removed"]` 读取，不混进文件路径集合里。
    """

    def __init__(self, files: dict[str, str], removed: list[str] | None = None):
        super().__init__(files)
        self.removed: list[str] = list(removed or [])

    def __missing__(self, key):
        if key == "removed":
            return self.removed
        raise KeyError(key)

    def get(self, key, default=None):
        """取文件映射值；键为 removed 时返回已删节点列表。"""
        if key == "removed":
            return self.removed
        return super().get(key, default)


_STORY_NODE_FILE_RE = re.compile(r"^\d{2}-.+\.md$")


def write_storyline(book: Book, blocks: dict[str, list[dict]]) -> StorylineWriteResult:
    """落盘：每节点一文件 + 一份总表。返回 {相对路径: 内容}（带 removed 列表）。

    阶段28 缺口②：故事线评审退回重做时，重写前先删旧节点文件
    `canon/故事线/**/NN-*.md`（只删匹配命名格式的节点文件，不碰 `_故事线.md`
    和其它文件），否则新旧两版节点混在目录里、资产索引会把旧版也数进去。
    """
    root = Path(book.content_root)
    story_dir = root / "canon" / "故事线"
    removed: list[str] = []
    if story_dir.is_dir():
        for old in sorted(story_dir.rglob("*.md")):
            if old.name == "_故事线.md" or not _STORY_NODE_FILE_RE.match(old.name):
                continue
            try:
                old.unlink()
                removed.append(old.relative_to(root).as_posix())
            except FileNotFoundError:
                pass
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
                f"origin: {n.get('origin') or ''}",
                f"expected_payoff: {n.get('expected_payoff') or ''}",
                f"touches: {n.get('touches')}",
                "---",
                "",
                f"## 起因",
                str(n.get("origin") or ""),
                "",
                f"## 预计兑现",
                str(n.get("expected_payoff") or ""),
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
        _write_verified(root / rel, text, node="storyline")
    return StorylineWriteResult(files, removed=removed)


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
    _write_verified(root / "canon" / "信息悬念地图.md", text, node="suspense")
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

    for key in ("worldview_md", "canon_md", "outline_md", "arc_md"):
        _require(pkg, key)
    # 阶段I：卷纲改由独立 prompt book_volume_outline 分步生成，book_world 不再强制产出；
    # 旧调用/旧书仍可带 volume_md（旧三节格式或新八段格式都接受）。
    pkg.setdefault("volume_md", "")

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
    if pkg.get("volume_md") and "## 〇、卷契约与对标回看" not in pkg["volume_md"]:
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
    # 阶段I：独立卷纲生成后再由服务层做八段/字数校验；这里不把卷纲计入短块判断。
    floors = {"worldview_md": 400, "canon_md": 120, "outline_md": 250}
    short = [f"{k}={_han_count(pkg[k])}<{v}" for k, v in floors.items()
             if _han_count(pkg[k]) < v]
    arc_chars = _han_count(pkg["arc_md"])
    if arc_chars < 100:
        short.append(f"arc_md={arc_chars}<100")
    if short:
        raise ValueError("书级材料过短（汉字数）：" + "、".join(short))
    return pkg


def check_world_era_naming(world: dict) -> list[dict]:
    """阶段Z1：书内用虚构纪年时，书级材料命名不得夹带真实朝代/纪年词（P2 提示，不阻断）。

    根因（阶段Y 回放）：书是架空纪年「宁和十一年」，canon 口径表却把物件叫「民国座钟」，
    正文一写就与书内纪年打架（gate 报 `语义·纪年混用`）。在源头（书级材料落盘前）提示。
    复用 semantic_consistency 的纪年锚抽取（`_extract_anchor_eras`）与真实纪年词表
    （`REAL_ERAS` / `_MODERN_YEAR_RE`），不另起一份词表；不动现有语义机检逻辑。
    - 锚取不到（真实历史背景 / 未标纪年）→ 返回空，不猜；
    - 锚存在 → 扫各书级块，逐行找真实纪年词与 19xx/20xx 年，每行命中一条 P2。
    """
    if not isinstance(world, dict):
        return []
    from server.services import semantic_consistency as _sc

    anchor_src = "\n".join(str(world.get(k) or "") for k in ("canon_md", "clock_md"))
    anchors = _sc._extract_anchor_eras(anchor_src)
    if not anchors:
        return []
    blocks = (
        ("口径表", "canon_md"),
        ("时间线", "clock_md"),
        ("世界观设定", "worldview_md"),
        ("总纲", "outline_md"),
        ("卷弧", "arc_md"),
        ("卷纲", "volume_md"),
        ("价目与道具", "price_md"),
    )
    ancs = "、".join(sorted(anchors))
    issues: list[dict] = []
    for label, key in blocks:
        text = str(world.get(key) or "")
        if not text:
            continue
        for line in text.splitlines():
            hits = [e for e in _sc.REAL_ERAS if e in line]
            m = _sc._MODERN_YEAR_RE.search(line)
            if m:
                hits.append(m.group(0).strip())
            if not hits:
                continue
            uniq = list(dict.fromkeys(hits))
            issues.append({
                "level": "P2",
                "kind": "语义·设定命名夹带真实纪年",
                "from": "book_bootstrap_content",
                "detail": (f"{label}出现真实纪年词「{'、'.join(uniq)}」（书内纪年为虚构纪年「{ancs}」）："
                           f"「{_text(line)[:80]}」"),
                "hint": "把带真实朝代/纪年词的命名改成中性叫法（如「旧座钟」），或统一到书内纪年",
            })
    return issues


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
    "## 一、本章必发生的 3 件事",
    "## 二、必须扣留（信息边界）",
    "## 三、章末钩子",
    "## 四、视角与 POV 不知道什么",
    "## 五、给写手的口气与拍感",
)

# 阶段AI：极简结构（structure=minimal）章纲卡：第一节改成「1 件事」，其余四节不变。
# 默认 full 仍用 _CARD_REQUIRED（上面的元组保持不变，既有测试/调用方零改动）。
_CARD_REQUIRED_MINIMAL = (CARD_FIRST_HEADING_MINIMAL,) + _CARD_REQUIRED[1:]


def card_required(structure: Any = "full") -> tuple[str, ...]:
    """按结构模式返回章纲卡必须逐字出现的 5 个二级标题。"""
    return _CARD_REQUIRED_MINIMAL if is_minimal(structure) else _CARD_REQUIRED

# 阶段V（V5）：「三、章末停点」更名「三、章末钩子」。旧卡（含阶段U/R 生成的卡）读回兼容：
# 新生成硬要求新标题；校验/读回时旧标题同样接受，不崩。
_CARD_HEADING_ALIASES: dict[str, tuple[str, ...]] = {
    "## 三、章末钩子": ("## 三、章末停点",),
}


def _card_heading_present(card: str, heading: str) -> str:
    """返回卡里实际命中的标题（本身或旧别名）；都没命中返回空串。"""
    for h in (heading,) + tuple(_CARD_HEADING_ALIASES.get(heading, ())):
        if h in card:
            return h
    return ""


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


def _normalize_card(raw: dict, core: dict, structure: Any = "full") -> dict:
    """归一化章纲卡并做 5 节结构校验；structure=minimal 时第一节标题为「1 件事」。

    阶段AI（极简模式）：除缺节/空节外，还确定性校验「五、给写手的口气与拍感」里逐字写了
    `MINIMAL_RULE_ANCHOR`（本章要在前 500 字内正面撞出一条规则）；缺失 → ValueError 走 card 节点重试。
    默认 structure=full 的校验与返回与阶段AH 完全一致（零改动）。
    """
    structure = normalize_structure(structure)
    required = card_required(structure)
    pkg = dict(raw or {})
    _pick(pkg, "chapter_card_md", ("chapter_card_md", "chapter_card", "card"))

    card = _require(pkg, "chapter_card_md")
    if not card.lstrip().startswith("# 章纲卡"):
        card = "# 章纲卡 · 第01章\n\n" + card
    missing = [s for s in required if not _card_heading_present(card, s)]
    if missing:
        raise ValueError("章纲卡缺结构：" + "、".join(missing))
    empty = [s for s in required
             if not _section_body(card, _card_heading_present(card, s))]
    if empty:
        raise ValueError("章纲卡有空节：" + "、".join(empty))
    if is_minimal(structure) and MINIMAL_RULE_ANCHOR not in card:
        raise ValueError(
            f"极简模式章纲卡缺规则前置句：必须在「五、给写手的口气与拍感」逐字写「{MINIMAL_RULE_ANCHOR}」"
        )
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
            "alias": _text(c.get("alias")),
            "role": _text(c.get("role")),
            "description": _text(c.get("description")),
            "appearance": _text(c.get("appearance")),
            "background_story": _text(c.get("background_story")),
            # 阶段I：角色卡 6 个完整字段（表面追求/深层渴望/弱点/错误相信/说话方式/第一卷弧线）
            "surface_want": _text(c.get("surface_want")),
            "deep_desire": _text(c.get("deep_desire")),
            "weakness": _text(c.get("weakness")),
            "first_volume_arc": _text(c.get("first_volume_arc")),
            "voice": _text(c.get("voice")) or "按身份与处境说话，勿串味",
            # 阶段28 缺口③：正面口气样本随新书角色卡一起落盘，scene_sim 会注入。
            "voice_samples": (c.get("voice_samples") if isinstance(c.get("voice_samples"), list)
                              and len(c.get("voice_samples")) >= 3
                              else _normalize_voice_samples(c.get("voice_samples"), _text(c.get("role")))),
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
        lines += [f"## {name}", ""]
        alias = _text(c.get("alias"))
        if alias and alias != "无":
            lines += [f"- 别名：{alias}"]
        lines += [_text(c.get("description")) or "（身份待补）", ""]
        if _text(c.get("appearance")):
            lines += [f"- 外貌：{_text(c.get('appearance'))}"]
        if _text(c.get("background_story")):
            lines += [f"- 背景：{_text(c.get('background_story'))}"]
        if _text(c.get("surface_want")):
            lines += [f"- 表面追求：{_text(c.get('surface_want'))}"]
        if _text(c.get("deep_desire")):
            lines += [f"- 深层渴望：{_text(c.get('deep_desire'))}"]
        if _text(c.get("weakness")):
            lines += [f"- 弱点：{_text(c.get('weakness'))}"]
        if _text(c.get("first_volume_arc")):
            lines += [f"- 第一卷弧线：{_text(c.get('first_volume_arc'))}"]
        lines += [f"- 声纹/说话方式与禁区：{_text(c.get('voice')) or '（待补）'}",
                  f"- 口气样本：{'｜'.join(c.get('voice_samples') or []) or '（待补）'}",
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
    """写核心卡文件（角色、风格范式、book.json）并读回校验。"""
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
        _write_verified(root / rel, text, node="core")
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
    _write_verified(root / rel, text, node="commit")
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
    # 阶段28 缺口①：新书必须有数字门禁真源，哪怕抽不出数字也要落一个合法空骨架。
    files["canon/numbers.json"] = _numbers_json(str(getattr(book, "name", "") or "未命名"), world, None)
    if graph:
        files["canon/世界观图谱.json"] = json.dumps(graph, ensure_ascii=False, indent=2)
        files["canon/设定.md"] = _setting_md(graph)
        files["canon/locations.json"] = _locations_json(graph)
        files["canon/items.json"] = _items_json(graph)
    for rel, text in files.items():
        if not text.strip():
            raise ValueError(f"书级文件为空：{rel}")
        _write_verified(root / rel, text, node="world")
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
    _write_verified(p, text, node="card")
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
    _write_verified(p, text, node="card")
    return {"canon/章纲追加伏笔.md": text}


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
    _write_verified(root / "canon" / "伏笔.md", text, node="foreshadow")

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
    _write_verified(root / "canon" / "伏笔.json", js, node="foreshadow")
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
        _write_verified(root / rel, text, node="card")
    return files
