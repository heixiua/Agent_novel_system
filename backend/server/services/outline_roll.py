"""细纲滚动生成：按章号自动定位所属卷/弧，装配上游真源，产出细纲。

对齐 ainovel-cli 的"卷弧双层滚动规划"：
- 不一次性规划全书，只生成**下一批**（当前需要的那几章）
- 每批都参考前文摘要与角色状态
- 上游真源：卷弧 > 卷纲 > canon，**不用总纲当依据**（历史教训）

机器职责（T1）：
1. 解析卷弧文件，算出第 N 章属于哪一卷哪一弧（不靠 LLM 记）
2. 装配口径表/时间锚/伏笔/在场名单
3. 检查是否已存在（幂等，不覆盖已有细纲）
4. 生成后校验：日期不许相对表述、不许含台词原句
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# 弧编号模式：V1-A / V2-C，也接受一键开书生成的「弧1：...」/「弧 1 ...」
ARC_RE = re.compile(r"(V\d+-[A-Z]|弧\s*\d+)")
# 章节范围：第1-5章 / 第1—5章 / （第1-5章）
RANGE_RE = re.compile(r"第\s*(\d+)\s*[-—–~至到]\s*(\d+)\s*章")

# 相对表述（禁）：只禁**当作时间锚**用的相对日期
# 2026-11-30 修：真细纲里"指向四年后台城破"是正当叙事（事件预期），
# 不能一棍子打死。只有出现在「date_in_story」或年月日位置时才判违规。
RELATIVE_DATE_RE = re.compile(r"(?:[一二三四五六七八九十百\d]+\s*年\s*(?:后|之后|以后)|来年|次年|翌年)")
# 明确的时间锚上下文（这些位置出现相对表述才是错的）
DATE_ANCHOR_CTX = re.compile(r"date_in_story[^\n]*|年号[^\n]*|大同[^\n]*|太清[^\n]*")
# 台词原句特征：成对引号包裹的长句
DIALOGUE_RE = re.compile(r"[「“][^」”]{8,}[」”]")

# 必需的段（用模糊关键词匹配，容忍不同写法）
REQUIRED_SECTIONS = [
    ("开写四问", "首部·开写四问"),
    ("四锚点", "0 四锚点"),
    ("上游溯源", "前置·上游溯源"),
]
# 场景段有多种叫法
SCENE_SECTION_KEYS = ("场景", "场景拍")


def parse_volume_arcs(arc_file: Path) -> dict:
    """解析卷弧文件，返回 {volume: int, arcs: [{code, name, start, end, raw_target}]}。

    卷弧文件格式（实测）：
      ### V1-A《第八十七份墓志》（第1-5章）
      或 **V1-A 第八十七份墓志**（第1-5章）
    """
    if not arc_file.is_file():
        return {"volume": 0, "arcs": []}

    text = arc_file.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"第\s*(\d+)\s*卷", arc_file.name)
    volume = int(m.group(1)) if m else 0

    arcs: list[dict] = []
    # 按行扫，找含弧编号且有章节范围的行
    lines = text.splitlines()
    for i, line in enumerate(lines):
        am = ARC_RE.search(line)
        if not am:
            continue
        rm = RANGE_RE.search(line)
        if not rm:
            # 范围可能在下一行
            for j in range(i + 1, min(i + 3, len(lines))):
                rm = RANGE_RE.search(lines[j])
                if rm:
                    break
        if not rm:
            continue

        code = am.group(1)
        # 弧名：《...》或紧随其后的文字；去掉开头的 · 和范围尾巴
        nm = re.search(r"《([^》]+)》", line)
        if nm:
            name = nm.group(1)
        else:
            name = line[am.end() :].strip(" 《》|")
        # 清理：去前导 "· "、去掉括号里的章节范围、去掉 ** 标记
        name = re.sub(r"^\s*[·・,，、]\s*", "", name)
        name = re.sub(r"[（(]\s*第\s*\d+\s*[-—–~至到]\s*\d+\s*章\s*[)）]", "", name)
        name = name.replace("*", "").strip(" ·・：:")
        name = name[:30]

        # 弧目标：该行之后到下一个弧之前的正文
        body_lines = []
        for j in range(i + 1, min(i + 40, len(lines))):
            if ARC_RE.search(lines[j]) and RANGE_RE.search(lines[j]):
                break
            body_lines.append(lines[j])
        raw_target = "\n".join(body_lines).strip()[:800]

        arcs.append(
            {
                "code": code,
                "name": name,
                "start": int(rm.group(1)),
                "end": int(rm.group(2)),
                "raw_target": raw_target,
            }
        )

    # 去重（同一 code 只留第一条）
    seen: set[str] = set()
    uniq = []
    for a in arcs:
        if a["code"] in seen:
            continue
        seen.add(a["code"])
        uniq.append(a)

    return {"volume": volume, "arcs": uniq}


def locate_arc(volumes: list[dict], chapter_no: int) -> dict | None:
    """给定章号，找它属于哪一卷哪一弧。"""
    for v in volumes:
        for a in v["arcs"]:
            if a["start"] <= chapter_no <= a["end"]:
                return {**a, "volume": v["volume"]}
    return None


def scan_all_volumes(outlines_dir: Path) -> list[dict]:
    """扫 outlines 目录下所有卷弧文件。"""
    out = []
    for p in sorted(outlines_dir.glob("卷弧_第*卷.md")):
        info = parse_volume_arcs(p)
        if info["arcs"]:
            out.append(info)
    return out


def existing_detail(outlines_dir: Path, chapter_no: int) -> Path | None:
    """返回指定章号已有细纲路径，不存在返回 None。"""
    p = outlines_dir / f"细纲_第{chapter_no:02d}章.md"
    return p if p.is_file() else None


def _read(p: Path, limit: int | None = None) -> str:
    if not p.is_file():
        return ""
    t = p.read_text(encoding="utf-8", errors="replace")
    return t[:limit] if limit else t


def build_context(book_root: Path, chapter_no: int) -> dict:
    """装配生成细纲需要的全部上游材料（确定性计算，不靠 LLM 记）。"""
    outlines = book_root / "outlines"
    plan = outlines / "01_大纲与规划"
    canon = book_root / "canon"

    volumes = scan_all_volumes(plan)
    arc = locate_arc(volumes, chapter_no)

    # 卷纲（含本卷要点）
    volume_context = ""
    if arc:
        vp = plan / f"卷纲_第{arc['volume']}卷.md"
        if not vp.is_file():
            # 第2-6卷可能合并在一个文件里
            vp = plan / "卷纲_第2–6卷.md"
        volume_context = _read(vp, 6000)

    # 口径表 + 时间锚 + 伏笔
    canon_parts = []
    for name, label in [
        ("口径表.md", "口径表（期限/羁押/名目/字数）"),
        ("clock.md", "时间锚（此刻谁已经知道什么）"),
    ]:
        t = _read(canon / name, 5000)
        if t:
            canon_parts.append(f"### {label}\n{t}")

    # 本章伏笔
    fj = canon / "foreshadow.json"
    if fj.is_file():
        try:
            data = json.loads(fj.read_text(encoding="utf-8"))
            arr = data.get("items") if isinstance(data, dict) else data
            hit = []
            for it in arr or []:
                if str(it.get("planted_chapter")) == str(chapter_no) or str(
                    it.get("planned_recover_chapter")
                ) == str(chapter_no):
                    hit.append(json.dumps(it, ensure_ascii=False)[:300])
            if hit:
                canon_parts.append("### 本章相关伏笔\n" + "\n".join(hit))
        except json.JSONDecodeError:
            pass

    canon_facts = "\n\n".join(canon_parts) or "（无 canon 数据）"

    # 在场名单
    cast = _read(canon / f"chapter_cast_第{chapter_no:02d}章.md", 3000) or "（未生成在场名单）"

    # 前文章节摘要（取前 3 章细纲的开写四问）
    prev_parts = []
    for n in range(max(1, chapter_no - 3), chapter_no):
        t = _read(plan / f"细纲_第{n:02d}章.md")
        if t:
            m = re.search(r"## 首部 · 开写四问(.*?)(?=\n## |\Z)", t, re.S)
            body = (m.group(1) if m else t)[:1200]
            prev_parts.append(f"【第{n}章】{body.strip()}")
    prev_chapters = "\n\n".join(prev_parts) or "（无前章细纲）"

    arc_context = "（未找到对应卷弧）"
    if arc:
        arc_context = (
            f"**{arc['code']}《{arc['name']}》（第{arc['start']}-{arc['end']}章，属第{arc['volume']}卷）**\n\n"
            f"{arc['raw_target']}"
        )

    return {
        "chapter_no": chapter_no,
        "arc": arc,
        "arc_context": arc_context,
        "volume_context": volume_context[:6000] or "（无卷纲）",
        "canon_facts": canon_facts,
        "cast": cast,
        "prev_chapters": prev_chapters,
    }


def validate_detail(text: str, chapter_no: int) -> dict:
    """生成后校验：时间锚禁相对表述、不许含台词原句、必须有核心结构。

    判据口径（2026-11-30 修正）：
    - 「四年后」这类词**只在时间锚位置**算违规（真细纲里"指向四年后台城破"是正当叙事）
    - 结构名用关键词模糊匹配，不写死序号（真细纲用 "1 本章三问" 而非 "1 场景拍"）
    """
    problems: list[str] = []
    warnings: list[str] = []

    # ① 时间锚位置的相对日期（P1：会让模型推错年号）
    for m in RELATIVE_DATE_RE.finditer(text):
        # 取该词所在整行，判断是不是时间锚语境
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        line = text[line_start : line_end if line_end > 0 else len(text)]
        if DATE_ANCHOR_CTX.search(line):
            problems.append(f"时间锚位置出现相对日期「{m.group(0)}」——必须写死原值：{line.strip()[:50]}")

    # ② 台词原句（细纲不该有，警告级：有可能是在引用规则）
    dl = DIALOGUE_RE.findall(text)
    if dl:
        warnings.append(f"疑似台词原句 {len(dl)} 处（细纲通常不含台词）：{dl[0][:20]}")

    # ③ 必须有核心结构（关键词模糊匹配）
    for key, label in REQUIRED_SECTIONS:
        if key not in text:
            problems.append(f"缺少必需结构：{label}")

    has_scene = any(k in text for k in SCENE_SECTION_KEYS)
    if not has_scene:
        problems.append("缺少场景段（应含「场景」或「场景拍」）")

    # ④ 章号必须对
    if f"第{chapter_no}章" not in text and f"第{chapter_no:02d}章" not in text:
        problems.append(f"正文里找不到章号 第{chapter_no}章")

    return {
        "ok": not problems,
        "problems": problems,
        "warnings": warnings,
        "chars": len(text),
    }
