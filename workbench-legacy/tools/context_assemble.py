#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""context_assemble.py —— 按任务最小装配上下文包（B+ / M3，2026-11-30）

问题背景（复盘轮26）：马良写章输入56字，我们曾灌42K，方向反了。
三断点：考据卡不在注入 / 注入的是约束不是素材 / 写前灌约束而非写前考据。

本模块学马良续写任务卡 + BizNovelStudio Context Broker：
  写第N章只装配写手真正需要的：
    ① 该章章纲卡（写手指令，若存在）
    ② 上一章状态（continuity summary + 出场人物当前状态）
    ③ 出场人物档案（voice/声纹）
    ④ 文风样本（若为空如实报缺，不静默塞废稿）
    ⑤ 生成前硬约束（memory_guard 输出）
    ⑥ 好稿标准指引（路径，不全文塞）
  每项标注字节数、来源、是否缺失；总大小可控（目标 < 8KB，对比42K）。

用法：
  python context_assemble.py --book 我在南梁写死法 --chapter 2
  python context_assemble.py --book 我在南梁写死法 --chapter 2 --json
"""
from __future__ import annotations
import argparse, json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BOOKS = ROOT / "novel_engine_local" / "02_书库"
TOOLS = HERE

BUDGET = 8 * 1024  # 8KB 目标上限（硬提示，不强制截断）


def _read(p: pathlib.Path, limit: int | None = None) -> tuple[str, bool]:
    """返回 (内容, 是否缺失)。"""
    if not p.is_file():
        return "", True
    t = p.read_text(encoding="utf-8", errors="replace")
    if limit and len(t) > limit:
        t = t[:limit] + f"\n…（截断，原{len(t)}字）"
    return t, False


def _chapter_card(bd: pathlib.Path, n: int) -> tuple[str, bool]:
    """章纲卡（新结构 outlines/02_章纲卡/第NN章.md）。"""
    return _read(bd / "outlines" / "02_章纲卡" / f"第{n:02d}章.md")


def _prev_state(bd: pathlib.Path, n: int) -> tuple[str, bool]:
    """上一章状态：适配 chapter_continuity.json 的真实结构。
    实测（2026-11-30，T6查证）：chapters.{"1":{places,main_place,start,end}}——
    真实字段只有地点/时间，没有 date/cast/summary。有啥报啥，不臆造字段。
    第1章没有上一章＝合理缺失（不是 bug），如实报。"""
    cf = bd / "canon" / "chapter_continuity.json"
    if not cf.is_file():
        return "", True
    try:
        d = json.loads(cf.read_text(encoding="utf-8"))
    except Exception:
        return "", True
    prev = d.get("chapters", {}).get(str(n - 1)) or d.get("_void_chapters", {}).get(str(n - 1))
    if not prev:
        return "", True  # 第1章没有上一章，如实报缺
    lines = [f"上一章（第{n-1}章）状态："]
    if prev.get("main_place"):
        lines.append(f"  主场景：{prev['main_place']}")
    if prev.get("places"):
        lines.append(f"  场景序列：{' → '.join(dict.fromkeys(prev['places']))}")  # 去重保序
    if prev.get("start") or prev.get("end"):
        lines.append(f"  时间：{prev.get('start','?')} → {prev.get('end','?')}")
    for k, lab in (("date", "日期"), ("cast", "出场"), ("summary", "梗概")):
        v = prev.get(k)
        if v:
            lines.append(f"  {lab}：{'/'.join(v) if isinstance(v, list) else v}")
    if not prev.get("summary"):
        lines.append("  （该文件只记录地点/时间，无梗概；衔接细节需读上一章正文或章纲卡）")
    return "\n".join(lines), False


def _cast_voices(bd: pathlib.Path, n: int, names: list[str]) -> tuple[str, bool]:
    """出场人物声纹。T6查证（2026-11-30）：声纹真源是 canon/characters.json 的
    voice/syntax_ban 字段，不是 character_state.json（那是滚动状态，不含声纹）。
    names 优先用传入名单；为空时从章纲卡『声纹』段解析『角色名：描述』。"""
    # 1) 定出场名单
    who = list(names)
    if not who:
        card, _ = _chapter_card(bd, n)
        if card:
            import re
            m = re.search(r"###?\s*声纹[^\n]*\n(.*?)(?=\n###?\s|\Z)", card, re.S)
            if m:
                for line in m.group(1).splitlines():
                    mm = re.match(r"\s*[-*]?\s*([\u4e00-\u9fff]{2,5})[：:]", line)
                    if mm and mm.group(1) not in who:
                        who.append(mm.group(1))
    # 2) 从 characters.json 读声纹（真源）
    cp = bd / "canon" / "characters.json"
    if not cp.is_file() or not who:
        return "", True
    try:
        d = json.loads(cp.read_text(encoding="utf-8"))
    except Exception:
        return "", True
    chars = {c.get("name") or c.get("id"): c for c in d.get("characters", []) if isinstance(c, dict)}
    out = []
    for name in who:
        c = chars.get(name)
        if not c:
            out.append(f"【{name}】无角色卡（地基告警：需人工核对）")
            continue
        voice = c.get("voice", "")
        if voice and "UNVERIFIED" not in voice:
            ban = c.get("syntax_ban", [])
            ban_s = ("禁：" + "/".join(str(x) for x in ban[:3])) if ban else ""
            out.append(f"【{name}】{voice[:300]} {ban_s}".strip())
        else:
            out.append(f"【{name}】声纹 UNVERIFIED（骨架登记，勿据此猜）")
    return "\n".join(out), False


def _style_samples(bd: pathlib.Path) -> tuple[str, bool, str]:
    """文风材料。T6查证（2026-11-30）：①style_samples.md 停用属实（内容已清空，
    旧稿废稿，不能当样本）；②但 materials/style_fingerprint.json（句长/段长/对白比/
    文白比/POV/高频句首）+ canon/style_bind.json（反讽密度/文书密度等）是现成结构化
    文风资产——接它们，不再因 style_samples 停用就报"文风全缺"。零新建资产。"""
    parts = []
    fp = bd / "materials" / "style_fingerprint.json"
    if fp.is_file():
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
            s = d.get("sentence", {}); pg = d.get("paragraph", {}); dl = d.get("dialogue", {})
            wb = d.get("wenbai", {})
            parts.append("【文风统计指纹（本书实测）】"
                         f"句长中位{s.get('median','?')}字/均{s.get('mean','?')}；"
                         f"段长均{pg.get('mean','?')}字；对白占比{dl.get('ratio','?')}；"
                         f"文白比{wb.get('ratio','?')}（{wb.get('note','')}）；"
                         f"高频句首：{'/'.join(x.get('start','') for x in d.get('top_sentence_starts', [])[:4])}")
        except Exception:
            pass
    bp = bd / "canon" / "style_bind.json"
    if bp.is_file():
        try:
            d = json.loads(bp.read_text(encoding="utf-8"))
            params = d.get("params", {})
            bits = [f"{k}={v}" for k, v in params.items()
                    if v and "字数" not in k and "废止" not in k]
            parts.append(f"【文风参数（主对标 {d.get('primary_dna','?')}）】" + "；".join(bits))
        except Exception:
            pass
    # style_samples.md：内容样本，如未被停用则附上
    p = bd / "bible" / "style_samples.md"
    note = ""
    if p.is_file():
        t = p.read_text(encoding="utf-8", errors="replace")
        if "⛔" in t[:500] or "停用" in t[:500]:
            note = "（style_samples.md 停用：旧稿废稿已清空，需新第1章 seal 后重抽；本项以结构化指纹替代）"
        else:
            parts.append("【真人散文样本】" + t[:1500])
    return ("\n".join(parts), False, note) if parts else ("", True, "无任何文风资产")


def _memory_guard(bd: pathlib.Path, n: int) -> tuple[str, bool]:
    """生成前硬约束（调用 memory_guard 的逻辑，这里简化读取其关键输出）。"""
    import subprocess
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(TOOLS / "memory_guard.py"),
             "--book", bd.name, "--chapter", str(n), "--inject"],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        return (r.stdout or "").strip(), not bool(r.stdout)
    except Exception as e:
        return "", True


def assemble(book: str, n: int) -> dict:
    bd = BOOKS / book
    if not bd.is_dir():
        return {"ok": False, "error": f"书不存在：{book}"}

    card, card_missing = _chapter_card(bd, n)
    prev, prev_missing = _prev_state(bd, n)

    # 从上一章 cast 推断出场人物（章纲卡也可覆盖，这里用简单口径）
    names = []
    if not prev_missing:
        import re
        m = re.search(r"出场：(.+)", prev)
        if m:
            names = [x.strip() for x in m.group(1).split("/") if x.strip()]
    voices, voices_missing = _cast_voices(bd, n, names)
    samples, samples_missing, samples_reason = _style_samples(bd)
    guard, guard_missing = _memory_guard(bd, n)

    std_path = ROOT / "workbench" / "_好稿标准_B写手指令.md"
    std_ref = f"好稿标准（写手必读）：{std_path.relative_to(ROOT).as_posix()}（不全文注入，写手开工前读）"

    parts = [
        ("① 章纲卡·写手指令", card, card_missing, "outlines/02_章纲卡/第%02d章.md" % n),
        ("② 上一章状态", prev, prev_missing, "canon/chapter_continuity.json (chapters.{n})"),
        ("③ 出场人物声纹", voices, voices_missing, "canon/characters.json (voice/syntax_ban)"),
        ("④ 文风指纹", samples, samples_missing,
         "materials/style_fingerprint.json + canon/style_bind.json" + ((" " + samples_reason) if samples_reason else "")),
        ("⑤ 生成前硬约束", guard, guard_missing, "memory_guard.py"),
        ("⑥ 好稿标准", std_ref, False, "引用路径"),
    ]

    body_parts, missing_list = [], []
    for label, content, missing, src in parts:
        if missing:
            missing_list.append({"part": label, "reason": src})
            body_parts.append(f"===== {label}【缺：{src}】=====\n（本项缺失，写手需人工补或标注不知道，禁止臆测）\n")
        else:
            body_parts.append(f"===== {label}（来源：{src}）=====\n{content}\n")

    body = "\n".join(body_parts)
    return {
        "ok": True,
        "book": book, "chapter": n,
        "bytes": len(body.encode("utf-8")),
        "budget": BUDGET,
        "within_budget": len(body.encode("utf-8")) <= BUDGET,
        "missing": missing_list,
        "parts": [{"label": p[0], "missing": p[2], "src": p[3],
                   "bytes": len((p[1] or "").encode("utf-8"))} for p in parts],
        "context": body,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = assemble(a.book, a.chapter)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        if not r.get("ok"):
            print(r.get("error")); sys.exit(2)
        print(f"=== 最小上下文包 · {r['book']} 第{r['chapter']}章 ===")
        print(f"总大小 {r['bytes']}B / 预算 {r['budget']}B —— {'OK' if r['within_budget'] else '超预算（需精简）'}")
        print("分项：")
        for p in r["parts"]:
            flag = "缺" if p["missing"] else "有"
            print(f"  [{flag}] {p['label']}: {p['bytes']}B  {p['src']}")
        if r["missing"]:
            print("\n缺口（写手需人工补/标注，禁止臆测）：")
            for m in r["missing"]:
                print(f"  - {m['part']}: {m['reason']}")
        print("\n" + "="*50 + "\n上下文正文：\n")
        print(r["context"])


if __name__ == "__main__":
    main()
