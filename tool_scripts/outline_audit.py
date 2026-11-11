# -*- coding: utf-8 -*-
"""outline_audit.py — 大纲一致性审计（卷弧 ↔ 卷纲 ↔ 总纲）

## 为什么需要（2026-11-11 血的教训）

调研会话按模板把「总纲 / 卷纲 / 卷弧」当三份独立文档各写一遍，结果：
  · 总纲前 10 章塞进了卷末内容（点破在弧 B、抽查在弧 I，却写在第 3、8 章）
  · 卷纲埋伏笔手写 2 条，卷弧实际 18 条
  · FS-099 被两卷重复回收
  · 第 6 卷卷纲写「只收不埋」，卷弧却埋了 19 条
  · V1-D 连续 5 章「不点破」，违反「每章 ≥1 爽点」

根因：模板只管形状，不管一致性。
本模块是**代码级防线**：以卷弧为唯一事实源，反向校验上层，并可自动聚合。

## 用法

    python outline_audit.py check --book 书名           # 只检查，不改文件
    python outline_audit.py sync  --book 书名           # 按卷弧重写卷纲的伏笔两节
    python outline_audit.py chapters --book 书名 --volume 1   # 打印该卷弧的章级清单

## 判定规则（P 级）

P0  同一 FS 被回收两次（跨弧或跨卷）
P0  卷纲声明的埋/收与卷弧实际不符（数量或编号差异）
P0  终卷（最后一卷）声明"只收不埋"，但卷弧存在新埋
P1  弧内 5 章无任何"爆/爽"信号（弧目标缺爽点词、情绪曲线爆值 <6）
P1  总纲「前 N 章逐章」与卷弧章段错位（关键事件出现在错误章号）
P1  FS 编号断层（出现空号区间）或跳号过大
P2  卷纲无「章数分配」或与弧章段不一致
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

_FS_RE = re.compile(r"FS-(\d{3,4})")
_ARC_RE = re.compile(r"^##\s*弧\s*V(\d+)-([A-Z]+)\s*[·・]\s*(.+?)（第(\d+)-(\d+)章）", re.M)
_CH = re.compile(r"第(\d+)-(\d+)章")


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def load_arcs(book: str) -> Dict[int, List[Dict[str, Any]]]:
    """解析所有卷弧文件 → {卷号: [弧...]}，每弧含章段与埋/收。"""
    od = bc.outline_dir(book)
    out: Dict[int, List[Dict[str, Any]]] = {}
    for p in sorted(od.glob("卷弧_第*卷.md")):
        m = re.search(r"第(\d+)卷", p.name)
        if not m:
            continue
        vno = int(m.group(1))
        text = _read(p)
        blocks = list(_ARC_RE.finditer(text))
        arcs = []
        for i, mm in enumerate(blocks):
            start = mm.start()
            end = blocks[i + 1].start() if i + 1 < len(blocks) else len(text)
            body = text[start:end]
            # 支持一弧多埋/多收：收集所有「本弧埋/本弧收」行
            plant_raws = re.findall(r"\*\*本弧埋\*\*[：:]\s*(.+)", body)
            rec_raws = re.findall(r"\*\*本弧收\*\*[：:]\s*(.+)", body)
            goal_m = re.search(r"\*\*弧目标\*\*[：:]\s*(.+)", body)
            curve_m = re.search(r"\*\*情绪曲线\*\*[：:]\s*(.+)", body)
            hook_m = re.search(r"\*\*弧末钩子\*\*[：:]\s*(.+)", body)
            plant_raw = "；".join(s.strip() for s in plant_raws)
            rec_raw = "；".join(s.strip() for s in rec_raws)
            arcs.append({
                "vol": int(mm.group(1)),
                "letter": mm.group(2),
                "name": mm.group(3).strip(),
                "ch_start": int(mm.group(4)),
                "ch_end": int(mm.group(5)),
                "goal": goal_m.group(1).strip() if goal_m else "",
                "curve": curve_m.group(1).strip() if curve_m else "",
                "hook": hook_m.group(1).strip() if hook_m else "",
                "plant_raw": plant_raw,
                "rec_raw": rec_raw,
                "plant": [f"FS-{x}" for raw in plant_raws for x in _FS_RE.findall(raw)],
                "recover": [f"FS-{x}" for raw in rec_raws for x in _FS_RE.findall(raw)],
            })
        if arcs:
            out[vno] = arcs
    return out


def load_volume_claims(book: str) -> Dict[int, Dict[str, List[str]]]:
    """解析卷纲声明的埋/收。"""
    od = bc.outline_dir(book)
    out: Dict[int, Dict[str, List[str]]] = {}
    for p in sorted(od.glob("卷纲_第*卷.md")):
        m = re.search(r"第(\d+)卷", p.name)
        if not m:
            continue
        vno = int(m.group(1))
        text = _read(p)
        pm = re.search(r"##\s*本卷需要埋的伏笔\s*\n(.*?)(?=\n##\s|\Z)", text, re.S)
        rm = re.search(r"##\s*本卷需要收的伏笔\s*\n(.*?)(?=\n##\s|\Z)", text, re.S)
        out[vno] = {
            "plant": [f"FS-{x}" for x in _FS_RE.findall(pm.group(1) if pm else "")],
            "recover": [f"FS-{x}" for x in _FS_RE.findall(rm.group(1) if rm else "")],
            "plant_text": (pm.group(1).strip() if pm else ""),
            "recover_text": (rm.group(1).strip() if rm else ""),
            "raw": text,
        }
    return out


def _cheap_arc(a: Dict[str, Any]) -> bool:
    """弧是否缺爽点信号：目标无爽点词 且 情绪曲线爆值 < 6。"""
    burst = 0
    m = re.search(r"爆\s*(\d+)", a["curve"])
    if m:
        burst = int(m.group(1))
    keywords = ("点破", "翻转", "救人", "指认", "翻盘", "回击", "反杀", "揭穿", "对质", "赢", "破局", "曝光", "打脸")
    has_kw = any(k in a["goal"] for k in keywords)
    return (not has_kw) and burst < 6


def check(book: str) -> Dict[str, Any]:
    arcs = load_arcs(book)
    vols = load_volume_claims(book)
    issues: List[Dict[str, Any]] = []

    def add(level: str, code: str, msg: str, **kw):
        issues.append({"level": level, "code": code, "msg": msg, **kw})

    if not arcs:
        return {"ok": False, "error": "没找到任何卷弧文件（卷弧_第N卷.md）"}

    # ── 1. 重复回收 ──
    rec_map: Dict[str, List[str]] = {}
    for vno, lst in sorted(arcs.items()):
        for a in lst:
            for fs in a["recover"]:
                rec_map.setdefault(fs, []).append(f"V{a['vol']}-{a['letter']}")
    for fs, where in rec_map.items():
        if len(where) > 1:
            add("P0", "DUP_RECOVER",
                f"{fs} 被回收 {len(where)} 次：{', '.join(where)}", fs=fs, at=where)

    # ── 2. 卷纲声明 vs 卷弧实际 ──
    for vno, lst in sorted(arcs.items()):
        act_plant = sorted({fs for a in lst for fs in a["plant"]})
        act_rec = sorted({fs for a in lst for fs in a["recover"]})
        claim = vols.get(vno)
        if not claim:
            add("P2", "NO_VOLUME", f"第{vno}卷有卷弧但无卷纲文件", vol=vno)
            continue
        c_plant = sorted(set(claim["plant"]))
        c_rec = sorted(set(claim["recover"]))
        if c_plant != act_plant:
            add("P0", "PLANT_MISMATCH",
                f"第{vno}卷埋伏笔：卷纲 {len(c_plant)} 条 {c_plant} ≠ 卷弧 {len(act_plant)} 条",
                vol=vno, claim=c_plant, actual=act_plant)
        if c_rec != act_rec:
            add("P0", "RECOVER_MISMATCH",
                f"第{vno}卷收伏笔：卷纲 {len(c_rec)} 条 {c_rec} ≠ 卷弧 {len(act_rec)} 条",
                vol=vno, claim=c_rec, actual=act_rec)

    # ── 3. 终卷只收不埋 ──
    last = max(arcs)
    lc = vols.get(last, {})
    ltext = lc.get("plant_text", "")
    says_none = ("无" in ltext and "不收" not in ltext and "短悬念" not in ltext)
    has_new = any(a["plant"] for a in arcs[last])
    if says_none and has_new:
        add("P0", "FINAL_VOL_CONTRADICTION",
            f"第{last}卷卷纲声明不埋伏笔，但卷弧存在新埋 "
            f"{sum(len(a['plant']) for a in arcs[last])} 条", vol=last)

    # ── 4. 薄弧 ──
    for vno, lst in sorted(arcs.items()):
        for a in lst:
            if _cheap_arc(a):
                add("P1", "THIN_ARC",
                    f"V{a['vol']}-{a['letter']}「{a['name']}」（第{a['ch_start']}-{a['ch_end']}章）"
                    f"缺爽点信号：目标无翻转类词，情绪爆值 <6",
                    arc=f"V{a['vol']}-{a['letter']}")

    # ── 5. FS 编号断层（卷弧内相邻差值 >1 即报） ──
    arc_fs = sorted({int(x.split("-")[1]) for lst in arcs.values() for a in lst
                     for x in a["plant"] + a["recover"]})
    gaps = []
    for i in range(1, len(arc_fs)):
        if arc_fs[i] - arc_fs[i - 1] > 1:
            gaps.append((arc_fs[i - 1], arc_fs[i]))
    if gaps:
        add("P1", "FS_GAP",
            f"FS 卷弧内编号断层 {len(gaps)} 处，最大 {max(b - a for a, b in gaps)} 号："
            f"{gaps[:5]}{'...' if len(gaps) > 5 else ''}")

    # ── 5b. 世界观悬念登记检查：设定.md 里的 FS 必须在卷弧至少出现一次（埋或收） ──
    wb = _read(bc.outline_dir(book) / "世界观设定.md")
    if wb:
        for m in re.finditer(r"\|\s*(FS-\d{3})\s*\|([^|]+?)\|", wb):
            fs_id, desc = m.group(1), m.group(2).strip()
            used = any(fs_id in (a["plant"] + a["recover"])
                       for lst in arcs.values() for a in lst)
            if not used:
                add("P1", "FS_UNREGISTERED",
                    f"世界观悬念 {fs_id}（{desc[:18]}）在 120 个卷弧里零引用——"
                    f"作家写正文时不会被提示埋/收，属于漏登记",
                    fs=fs_id)

    # ── 6. 卷纲章数分配 ──
    for vno, lst in sorted(arcs.items()):
        claim = vols.get(vno)
        if not claim:
            continue
        m = re.search(r"##\s*章数分配\s*\n(?:.*?)第\s*(\d+)\s*章\s*-\s*第\s*(\d+)\s*章",
                      claim["raw"], re.S)
        if not m:
            add("P2", "NO_CH_RANGE", f"第{vno}卷卷纲没有可解析的「章数分配」", vol=vno)
            continue
        cs, ce = int(m.group(1)), int(m.group(2))
        acs = min(a["ch_start"] for a in lst)
        ace = max(a["ch_end"] for a in lst)
        if (cs, ce) != (acs, ace):
            add("P2", "CH_RANGE_MISMATCH",
                f"第{vno}卷卷纲章段 {cs}-{ce} ≠ 卷弧章段 {acs}-{ace}", vol=vno)

    # ── 7. 章段连续性 ──
    for vno, lst in sorted(arcs.items()):
        lst = sorted(lst, key=lambda a: a["ch_start"])
        for i in range(1, len(lst)):
            if lst[i]["ch_start"] != lst[i - 1]["ch_end"] + 1:
                add("P1", "ARC_GAP",
                    f"第{vno}卷弧章段不连续："
                    f"V{vno}-{lst[i-1]['letter']} 止于 {lst[i-1]['ch_end']}，"
                    f"V{vno}-{lst[i]['letter']} 起于 {lst[i]['ch_start']}",
                    vol=vno)

    # ── 8. 总纲前 N 章 vs 卷弧（关键词落位） ──
    outline = _read(bc.outline_dir(book) / "总纲_定稿.md")
    if outline:
        mk = re.search(r"##\s*五、前\s*(\d+)\s*章", outline) or \
             re.search(r"前\s*(\d+)\s*章逐章", outline)
        if mk:
            sec = outline[mk.start():]
            sec = sec.split("\n## ")[0]
            v1 = {a["letter"]: a for a in arcs.get(1, [])}
            # 抽取总纲前 N 章里提到的事件关键词及其章号
            probes = [
                ("点破", ("点破救人", "当众点破", "点破同事")),
                ("抽查", ("抽查", "叫号")),
                ("档案查不到", ("查不到",)),
            ]
            neg = ("没点破", "不点破", "犹豫", "没出声", "判不了")
            for label, kws in probes:
                line_no = None
                for line in sec.splitlines():
                    lm = re.match(r"^\s*(\d+)[\.、]\s*(.+)", line)
                    if not lm:
                        continue
                    txt = lm.group(2)
                    if any(n in txt for n in neg):
                        continue
                    if any(k in txt for k in kws):
                        line_no = int(lm.group(1))
                        break
                if line_no is None:
                    continue
                real = None
                for a in arcs.get(1, []):
                    if a["ch_start"] <= line_no <= a["ch_end"]:
                        real = a
                        break
                if not real:
                    continue
                # 事件可以落在「弧目标」里，也可以落在「弧末钩子」里 ——
                # 钩子本身就是该弧的收束事件（如 V1-B 钩子「查不到这条记录」，
                # 正对应总纲第 10 章）。只查 goal 会误报。
                hay = (real["goal"] + " " + real.get("hook", ""))
                if not any(k in hay for k in kws):
                    add("P1", "OUTLINE_ARC_MISALIGN",
                        f"总纲说第 {line_no} 章发生「{label}」，但该章所属 "
                        f"V{real['vol']}-{real['letter']}「{real['name']}」"
                        f"的目标/钩子里都没有该事件"
                        f"（目标「{real['goal'][:30]}」／钩子「{real.get('hook','')[:30]}」）",
                        chapter=line_no, arc=f"V{real['vol']}-{real['letter']}")

    p0 = [i for i in issues if i["level"] == "P0"]
    p1 = [i for i in issues if i["level"] == "P1"]
    p2 = [i for i in issues if i["level"] == "P2"]
    return {
        "ok": not p0,
        "book": book,
        "volumes": len(arcs),
        "arcs": sum(len(v) for v in arcs.values()),
        "fs_total": len(arc_fs),
        "counts": {"P0": len(p0), "P1": len(p1), "P2": len(p2)},
        "issues": issues,
    }


def sync_volumes(book: str, dry_run: bool = False) -> Dict[str, Any]:
    """按卷弧聚合，重写各卷卷纲的「埋伏笔 / 收伏笔」两节。"""
    import safe_io

    arcs = load_arcs(book)
    od = bc.outline_dir(book)
    changed = []

    for vno, lst in sorted(arcs.items()):
        p = od / f"卷纲_第{vno}卷.md"
        if not p.exists():
            continue
        text = _read(p)

        # 埋：FS编号 + 首个出处弧 + 内容摘要（从弧名取）
        plant_lines = []
        seen = set()
        for a in sorted(lst, key=lambda x: x["ch_start"]):
            if a["plant"] and a["plant_raw"]:
                for fs in a["plant"]:
                    if fs in seen:
                        continue
                    seen.add(fs)
                    plant_lines.append(
                        f"- **{fs}**（V{vno}-{a['letter']} 第{a['ch_start']}-{a['ch_end']}章）："
                        f"{a['plant_raw'].replace(fs, '').strip(' ；;、') or a['name']}")
        rec_lines = []
        seen_r = set()
        for a in sorted(lst, key=lambda x: x["ch_start"]):
            if a["recover"] and a["rec_raw"]:
                for fs in a["recover"]:
                    if fs in seen_r:
                        continue
                    seen_r.add(fs)
                    rec_lines.append(
                        f"- **{fs}**（V{vno}-{a['letter']} 第{a['ch_start']}-{a['ch_end']}章回收）"
                        f"：{a['rec_raw'].replace(fs, '').strip(' ；;、') or '（见卷弧）'}")

        plant_block = "\n".join(plant_lines) if plant_lines else "- 无"
        rec_block = "\n".join(rec_lines) if rec_lines else "- 无"

        new = re.sub(
            r"##\s*本卷需要埋的伏笔\s*\n.*?(?=\n##\s|\Z)",
            f"## 本卷需要埋的伏笔\n{plant_block}\n",
            text, count=1, flags=re.S)
        new = re.sub(
            r"##\s*本卷需要收的伏笔\s*\n.*?(?=\n##\s|\Z)",
            f"## 本卷需要收的伏笔\n{rec_block}\n",
            new, count=1, flags=re.S)

        if new != text:
            if not dry_run:
                safe_io.write_text_atomic(p, new.rstrip() + "\n", mark_complete=False)
            changed.append({"vol": vno, "plant": len(plant_lines), "recover": len(rec_lines)})

    return {"ok": True, "book": book, "synced": changed, "dry_run": dry_run}


def chapters(book: str, volume: int) -> Dict[str, Any]:
    """打印某卷 章 → 弧 映射，供总纲「前 N 章」对齐使用。"""
    arcs = load_arcs(book).get(volume, [])
    rows = [{"ch_start": a["ch_start"], "ch_end": a["ch_end"],
             "arc": f"V{a['vol']}-{a['letter']}", "name": a["name"],
             "goal": a["goal"]} for a in sorted(arcs, key=lambda x: x["ch_start"])]
    return {"ok": True, "book": book, "volume": volume, "arcs": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description="大纲一致性审计（卷弧 ↔ 卷纲 ↔ 总纲）")
    ap.add_argument("cmd", choices=["check", "sync", "chapters"])
    ap.add_argument("--book", required=True)
    ap.add_argument("--volume", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.cmd == "check":
        r = check(args.book)
    elif args.cmd == "sync":
        r = sync_volumes(args.book, dry_run=args.dry_run)
    else:
        r = chapters(args.book, args.volume)

    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
