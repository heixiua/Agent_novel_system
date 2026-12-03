# -*- coding: utf-8 -*-
"""report_page.py —— 诊断独立报告页（照马良 benchmark-report / human-report-print）

## 马良的路由（代码里挖出来的）
- `/novels/:novelId/benchmark-report/:reportId` —— 基准对比报告页
- `/novels/:novelId/human-report-print` —— 人类报告打印页
- `/editor/:novelId/evidence-print` —— 证据打印页

**关键**：诊断结果不是右栏一块小面板，而是**独立、可打印、可分享的报告页**。

## 我们现状
判据结果只在终端/右栏面板，看完就没了，不能存档、不能给人看。
而出资人要的是"好文章 + 系统减负"，报告是让别人（或未来的自己）复核的依据。

## 这个工具做什么
把一章的所有判据结果 + 审稿意见 + 档案摘要，生成一个**自包含 HTML 报告页**：
- 顶部：判定结论（放行/拦截）、字数、日期
- 中部：五条判据的数值 + 真人基准带对照（**可视化**）
- 下部：审查 agent 的意见（分三类）
- 底部：人抽读清单（勾选式）
- **可打印**（@media print）、无外部依赖

## 用法
  python report_page.py --book 我在南梁写死法 --chapter 3
  python report_page.py --book 我在南梁写死法 --chapter 3 --open
"""
from __future__ import annotations
import argparse, html, json, pathlib, re, subprocess, sys, webbrowser
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
ENG = ROOT / "novel_engine_local" / "01_引擎"
CHECKS = ENG / "gates" / "checks"

BASE_BANDS = {
    "悬空设景": "≤28.29/万字（五本神作上限）",
    "转折率": "45.9%~75.8%（神作 p5~max）",
    "段落密度": "≤9.13个/千字（神作上限，中位3.53）",
    "认知动词": "≤0.57/万字（神作上限）",
    "陈词": "≤0.85/万字（神作上限）",
}


def run_check(fn, path):
    p = CHECKS / fn
    if not p.is_file():
        return None
    r = subprocess.run([sys.executable, "-X", "utf8", str(p), "--file", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout


def parse_check(out, key):
    """从检查器输出抽数值和判定。"""
    if not out:
        return {"value": "—", "verdict": "缺失", "detail": ""}
    p1 = "P1: 1" in out
    p2 = "P2: 1" in out
    verdict = "拦" if p1 else ("提醒" if p2 else "过")
    line = next((l for l in out.splitlines() if "汉字" in l or "叙述段" in l), "")
    issues = [l.strip() for l in out.splitlines() if l.strip().startswith("[P1]")]
    return {"value": line.strip()[:120], "verdict": verdict,
            "detail": "；".join(i[4:80] for i in issues)}


def esc(s): return html.escape(str(s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--open", action="store_true")
    a = ap.parse_args()

    bd = BOOKS / a.book
    ch = None
    for name in (f"第{a.chapter:02d}章.md", f"第{a.chapter:02d}章_最终定稿.md"):
        p = bd / "chapters" / name
        if p.is_file():
            ch = p; break
    if not ch:
        print("找不到正文"); sys.exit(2)

    checks = []
    for fn, label in [("turn_check.py", "转折率"),
                      ("style_baseline_check.py", "悬空设景"),
                      ("para_split_check.py", "段落密度"),
                      ("cliches_check.py", "认知动词+陈词")]:
        r = parse_check(run_check(fn, ch), label)
        r["label"] = label
        r["band"] = BASE_BANDS.get(label, "")
        checks.append(r)

    # 审稿意见
    review = ""
    rp = bd / "evidence" / f"审稿_第{a.chapter:02d}章.md"
    if rp.is_file():
        review = rp.read_text(encoding="utf-8")

    # 档案摘要
    arch = ""
    ap_ = bd / "档案" / f"第{a.chapter:02d}章.md"
    if ap_.is_file():
        m = re.search(r"## 这一章实际发生了什么\s*\n(.*?)(?=\n## )", ap_.read_text(encoding="utf-8"), re.S)
        if m:
            arch = m.group(1).strip()

    blocked = sum(1 for c in checks if c["verdict"] == "拦")
    verdict = "不可放行" if blocked else "判据通过（仍需人抽读）"

    rows = "".join(
        f"<tr><td><b>{esc(c['label'])}</b></td>"
        f"<td>{esc(c['value'])}</td>"
        f"<td class='band'>{esc(c['band'])}</td>"
        f"<td><span class='v {c['verdict']}'>{esc(c['verdict'])}</span></td></tr>"
        f"{('<tr><td colspan=4 class=detail>'+esc(c['detail'])+'</td></tr>') if c['detail'] else ''}"
        for c in checks)

    review_html = ""
    if review:
        # 把 ### 意见 N 转成卡片
        # 先把「## 总体」段切出来，剩下的才是 ### 意见卡片
        mm = re.split(r"(?m)^##\s+总体", review)
        review_body = mm[0]
        if len(mm) > 1:
            summary = (f"<h2>总体（审查 agent 小结）</h2>"
                       f"<p class='arch'>{esc(mm[1].strip()[:900])}</p>")
        else:
            summary = ""
        parts = re.split(r"(?m)^###\s+", review_body)
        cards = []
        for p in parts[1:]:
            title = p.splitlines()[0]
            body = "\n".join(p.splitlines()[1:])
            cls = "conflict" if "明确冲突" in title else ("confirm" if "需确认" in title else "suggest")
            cards.append(f"<div class='op {cls}'><h4>{esc(title)}</h4><pre>{esc(body[:600])}</pre></div>")
        review_html = ("<h2>审查意见（分三类，交人判断）</h2>" + "".join(cards) + summary)

    arch_html = f"<h2>这一章实际发生了什么（档案员）</h2><p class='arch'>{esc(arch[:800])}</p>" if arch else ""

    doc = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>诊断报告 · 《{esc(a.book)}》第{a.chapter}章</title>
<style>
:root{{--paper:#f5f3ee;--ink:#26241f;--ink2:#6f6a60;--line:#ded9ce;--accent:#4a6350;
      --danger:#a34b42;--warn:#9a7134;--panel:#fffdf8;}}
*{{box-sizing:border-box}}
body{{margin:0;padding:36px 6%;background:var(--paper);color:var(--ink);
      font:14px/1.75 -apple-system,"Segoe UI","Noto Sans CJK SC",sans-serif;}}
.wrap{{max-width:980px;margin:0 auto;}}
header{{border-bottom:2px solid var(--ink);padding-bottom:14px;margin-bottom:24px;}}
h1{{font-size:22px;margin:0 0 6px;}} .sub{{color:var(--ink2);font-size:12px;}}
.verdict-big{{font-size:26px;font-weight:700;margin:18px 0;color:var(--danger);}}
.verdict-big.ok{{color:var(--accent);}}
table{{width:100%;border-collapse:collapse;margin:12px 0 24px;background:var(--panel);}}
th,td{{border:1px solid var(--line);padding:9px 11px;text-align:left;vertical-align:top;font-size:12px;}}
th{{background:var(--paper);font-weight:600;}}
.band{{color:var(--ink2);font-size:11px;}} .detail{{color:var(--ink2);background:var(--paper);}}
.v{{display:inline-block;padding:1px 8px;border-radius:4px;font-size:11px;}}
.v.过{{background:#dfe9df;color:var(--accent);}}
.v.拦{{background:#f3dcd9;color:var(--danger);}}
.v.提醒{{background:#f2e7cf;color:var(--warn);}}
h2{{font-size:16px;margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line);}}
.op{{border-left:3px solid var(--line);padding:8px 14px;margin:10px 0;background:var(--panel);}}
.op.conflict{{border-color:var(--danger);}} .op.confirm{{border-color:var(--warn);}}
.op.suggest{{border-color:var(--accent);}} .op h4{{margin:0 0 6px;font-size:13px;}}
.op pre{{margin:0;white-space:pre-wrap;font:12px/1.6 inherit;color:var(--ink2);}}
.arch{{background:var(--panel);border:1px solid var(--line);padding:12px 14px;border-radius:8px;}}
.checklist{{background:var(--panel);border:1px solid var(--line);padding:14px 18px;border-radius:8px;}}
.checklist label{{display:block;padding:5px 0;}}
footer{{margin-top:30px;padding-top:14px;border-top:1px solid var(--line);
        color:var(--ink2);font-size:11px;}}
@media print{{body{{background:#fff;padding:0}} .wrap{{max-width:none}} }}
</style></head><body><div class="wrap">
<header><h1>诊断报告 · 《{esc(a.book)}》第 {a.chapter} 章</h1>
<div class="sub">生成于 {datetime.now():%Y-%m-%d %H:%M} ｜ 判据以五本神作真人语料为基准 ｜ 判据绿≠好文章</div></header>
<div class="verdict-big {('ok' if not blocked else '')}">{esc(verdict)}（{blocked} 项拦截）</div>
<h2>五条判据（真人基准带对照）</h2>
<table><tr><th>判据</th><th>实测</th><th>真人基准</th><th>判定</th></tr>{rows}</table>
{arch_html}
{review_html}
<h2>人抽读清单（机器代替不了）</h2>
<div class="checklist">
<label><input type="checkbox"> 档案记的事实对不对（人名/时间/数值）</label>
<label><input type="checkbox"> 这一章局面变了没有（有没有"不对劲"和决定）</label>
<label><input type="checkbox"> 有没有视角越界 / 人物名用错 / 身份错位</label>
<label><input type="checkbox"> 章末落在人物的动作或决定上，而不是风景/情绪</label>
<label><input type="checkbox"> 读起来是人话，没有"判断：/代价："这类写作笔记</label>
</div>
<footer>本报告只收录可复核的证据。分数不是目标，能指出原文位置的意见才是。
打印用 Ctrl+P，样式已适配。</footer>
</div></body></html>"""

    dest = bd / "evidence" / f"诊断报告_第{a.chapter:02d}章.html"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(doc, encoding="utf-8", newline="\n")
    print(f"✓ 已生成独立报告页：{dest}")
    print(f"  判定：{verdict}｜{len(checks)} 条判据｜审稿意见 {'有' if review else '无'}｜档案 {'有' if arch else '无'}")
    if a.open:
        webbrowser.open(dest.as_uri())


if __name__ == "__main__":
    main()
