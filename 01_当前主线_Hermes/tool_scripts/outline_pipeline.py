# -*- coding: utf-8 -*-
"""
outline_pipeline.py — 新书总纲流水线（闭环入口②）

点子 → 调研 → 3版总纲PK → Critic打分 → 人工裁决 → 卷一卷纲 + 规则回填

状态机（写进 book.json 的 phase + 大纲目录里的候选文件，断点可续）：
    init → researching → drafted(3候选) → scored → picked(定稿+卷纲)

用法：
    python tool_scripts/outline_pipeline.py new    --book "书名" --idea "一句话点子" [--bench 龙族]
    python tool_scripts/outline_pipeline.py status --book "书名"
    python tool_scripts/outline_pipeline.py pick   --book "书名" --cand A [--chapters 10]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

TOOL_DIR = Path(__file__).resolve().parent
PYTHON_EXE = sys.executable

CANDS = {"A": "强冲突快节奏：第一章就把主角逼到墙角，金手指带明确代价",
         "B": "悬疑慢热：世界观本身是谜面，读者和主角一起拼图",
         "C": "人物驱动：卖点是一群立得住的人，事件围绕关系网引爆"}

SYSTEM_CREATOR = (
    "你是顶级中文网文企划编辑。产出必须落地可写：拒绝空泛形容词，"
    "每个设定都要能直接指导章节写作。全程中文。")


def run_agent(agent: str, prompt: str, system: str = SYSTEM_CREATOR,
              temperature: float = 0.9, max_tokens: int = 8192) -> str:
    r = subprocess.run(
        [PYTHON_EXE, str(TOOL_DIR / "codex_api_call.py"),
         "--agent", agent, "--system", system, "--prompt", prompt,
         "--temperature", str(temperature), "--max-tokens", str(max_tokens)],
        capture_output=True, text=True, timeout=600,
        cwd=str(TOOL_DIR.parent))
    if r.returncode != 0:
        raise RuntimeError(f"agent {agent} 失败: {r.stderr[-400:]}")
    try:
        d = json.loads(r.stdout)
        if not d.get("success"):
            raise RuntimeError(d.get("error", "unknown"))
        return d["content"]
    except json.JSONDecodeError:
        return r.stdout.strip()


def _meta(name: str) -> dict:
    p = bc.meta_path(name)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save_meta(name: str, meta: dict) -> None:
    bc.meta_path(name).parent.mkdir(parents=True, exist_ok=True)
    bc.meta_path(name).write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


# ── 给插件用的：列出总纲阶段的所有产物与状态（只读）──────────
def inspect_outline(book: str) -> dict:
    """返回该书写到哪一步、有哪些候选、评审结论。

    插件用它渲染「总纲」区：三版候选能不能点开、评审推荐哪版、
    是否已经定稿。全部按文件存在性现算，不读缓存。
    """
    odir = bc.outline_dir(book)
    meta = _meta(book)

    def head(path, limit=400):
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")[:limit]

    cands = []
    for cid, angle in CANDS.items():
        p = odir / f"总纲_候选{cid}.md"
        cands.append({
            "id": cid,
            "angle": angle,
            "exists": p.exists(),
            "chars": len(p.read_text(encoding="utf-8")) if p.exists() else 0,
        })

    report_p = odir / "总纲_评审报告.md"
    final_p = odir / "总纲_定稿.md"
    volume_p = odir / f"卷一_卷纲_前10章.md"
    research_p = odir / "调研笔记.md"

    # 从评审报告里抠出 RECOMMEND: A|B|C
    recommend = None
    if report_p.exists():
        m = re.search(r"RECOMMEND[:：]\s*([ABC])", report_p.read_text(encoding="utf-8"))
        if m:
            recommend = m.group(1)

    return {
        "book": book,
        "phase": meta.get("phase", "init"),
        "idea": meta.get("one_line_idea", ""),
        "benchmark": meta.get("benchmark", ""),
        "candidates": cands,
        "hasResearch": research_p.exists(),
        "hasReport": report_p.exists(),
        "reportExcerpt": head(report_p, 1200),
        "recommend": recommend,
        "hasFinal": final_p.exists(),
        "hasVolume": volume_p.exists(),
        "finalExcerpt": head(final_p, 600),
    }


# ── new：调研 + 3候选 + 打分 ────────────────────────────
def step_new(book: str, idea: str, bench: str) -> None:
    meta = _meta(book)
    if idea:
        meta["one_line_idea"] = idea
    if bench:
        meta["benchmark"] = bench
    odir = bc.outline_dir(book)
    odir.mkdir(parents=True, exist_ok=True)

    # 1. 调研（失败不阻塞：没网/没key也能跑）
    research = ""
    try:
        from web_search import web_search
        qs = [f"{bench or '网文'} 同类题材 套路 读者吐槽",
              f"{idea[:40]} 类似作品 设定"]
        lines = []
        for q in qs:
            for r in web_search(q, top_n=3):
                lines.append(f"- {r['title']}：{r['snippet'][:120]}")
        research = "\n".join(lines)
        (odir / "调研笔记.md").write_text(
            f"# 调研笔记（自动）\n\n{research}\n", encoding="utf-8")
        print("  调研笔记 ✓")
    except Exception as e:
        print(f"  调研跳过（{type(e).__name__}），继续")

    # 2. 三版总纲PK
    drafts = {}
    for cid, angle in CANDS.items():
        p = odir / f"总纲_候选{cid}.md"
        if p.exists():
            drafts[cid] = p.read_text(encoding="utf-8")
            print(f"  候选{cid} 已存在，跳过生成")
            continue
        prompt = f"""基于以下企划写一份【长篇小说总纲】（角度{cid}：{angle}）。

一句话点子：{meta.get('one_line_idea','')}
对标作品：{meta.get('benchmark','无')}
读者调研摘要：
{research[:1500] or '（无）'}

必须包含，缺一不可：
1. 书名3个备选 + 一句话卖点（30字内）
2. 世界观规则表：力量体系分几级、每级的代价与限制（禁止无代价变强）
3. 主角：起点（他缺什么）、金手指（代价是什么）、欲望与恐惧
4. 核心配角5人：各自欲望，不许是工具人
5. 主线三卷：每卷核心冲突+主角代价+卷末反转
6. 前10章逐章一句话梗概（第1章必须有钩子）
7. 三条独创性声明：这份大纲哪里和市面上同类不同
直接输出正文，不要解释。"""
        drafts[cid] = run_agent("creator", prompt, temperature=0.9)
        p.write_text(drafts[cid], encoding="utf-8")
        print(f"  候选{cid} ✓")

    meta["phase"] = "drafted"
    _save_meta(book, meta)

    # 3. Critic 打分
    score_p = odir / "总纲_评审报告.md"
    if not score_p.exists():
        joined = "\n\n".join(
            f"=====候选{cid}=====\n{t[:4000]}" for cid, t in drafts.items())
        prompt = f"""你是毒舌企划评审。给三份总纲按6维打分（每项10分）并给总分与淘汰理由：
①独创性（换个皮的套路=低分）②可写性（设定能否直接指导章节）③冲突引擎（不靠巧合能否持续供冲突）
④角色立体度⑤付费钩子密度⑥目标读者匹配。对标：{meta.get('benchmark','未指定')}
特别检查：力量体系有没有写明代价；前10章第1章有没有钩子；配角是否有独立欲望。

{joined}

输出格式：
每候选一段：分数表 + 致命伤（没有就写「无」）
最后一行必须：RECOMMEND: A|B|C|无"""
        report = run_agent("setting_auditor", prompt, temperature=0.2)
        score_p.write_text(
            f"# 总纲评审报告\n\n生成于 {datetime.now():%F %T}\n\n{report}\n",
            encoding="utf-8")
    meta["phase"] = "scored"
    meta["pending_decisions"] = [
        f"阅读 {score_p.name}，跑 pick --cand A|B|C 定稿"]
    _save_meta(book, meta)
    print(f"\n三份候选与评审已就绪：{odir}")
    print(f"人审后执行: python tool_scripts/outline_pipeline.py pick "
          f'--book "{book}" --cand A')
    bc.refresh_status(book)


# ── pick：裁决 + 卷纲 + 规则回填 ────────────────────────
def step_pick(book: str, cand: str, chapters: int) -> None:
    meta = _meta(book)
    odir = bc.outline_dir(book)
    src = odir / f"总纲_候选{cand}.md"
    if not src.exists():
        raise FileNotFoundError(src)

    final = odir / "总纲_定稿.md"
    final.write_text(
        f"> 人工裁决采用候选{cand}，{datetime.now():%F %T}\n\n"
        + src.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"  总纲定稿 ✓ {final.name}")

    # 卷一卷纲（含前 chapters 章节拍）
    vp = odir / f"卷一_卷纲_前{chapters}章.md"
    if not vp.exists():
        prompt = f"""根据以下总纲，细化【卷一卷纲】：
- 卷核心冲突一句话；
- 第1~{chapters}章逐章节拍：每章给【场景/出场人物/冲突/信息增量/章末钩子】五项，
  每章不超过120字，禁止写成段落散文；
- 卷内埋设伏笔清单（编号F001起，标注计划回收章）。

总纲：
{final.read_text(encoding='utf-8')[:6000]}"""
        vp.write_text(run_agent("router", prompt, temperature=0.6),
                      encoding="utf-8")
        print(f"  卷纲 ✓ {vp.name}")

    # 规则回填（让 world_check 上线即有牙齿）
    rp = bc.rules_path(book)
    rules = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    if not rules.get("realm_order"):
        prompt = f"""从总纲提取执行规则，只输出一个JSON对象（不要解释）：
{{"title":"书名","protagonist_name":"主角名","protagonist_pronoun":"他或她",
"female_names":["所有已知女性角色名"],
"realm_order":["力量等级从低到高全列表"],
"power_rules_md":"给执笔Agent的能力铁律3-6条，含代价/越级限制",
"worldview_forbidden":["本书世界观不该出现的词"]}}

总纲：
{final.read_text(encoding='utf-8')[:6000]}"""
        out = run_agent("setting_auditor", prompt, temperature=0.1)
        m = re.search(r"\{.*\}", out, re.DOTALL)
        if m:
            try:
                got = json.loads(m.group(0))
                rules.setdefault("characters", {})["protagonist_pronouns"] = {
                    "subject": got.get("protagonist_pronoun", "他"),
                    "forbidden": ["她" if got.get("protagonist_pronoun") == "他" else "他"]}
                rules["protagonist_name"] = got.get("protagonist_name", "")
                rules["female_names"] = got.get("female_names", [])
                rules["realm_order"] = got.get("realm_order", [])
                if got.get("realm_order"):
                    rules["high_realm_pattern"] = "|".join(
                        re.escape(r) for r in got["realm_order"][-3:])
                rules["power_rules_md"] = got.get("power_rules_md", "")
                rules.setdefault("worldview", {})[
                    "forbidden_terms"] = got.get("worldview_forbidden", [])
                rules["_回填自"] = f"{final.name} ({datetime.now():%F})"
                rp.write_text(json.dumps(rules, ensure_ascii=False, indent=1),
                              encoding="utf-8")
                print("  规则回填 ✓（world_check 已带电）")
            except json.JSONDecodeError:
                print("  ⚠ 规则JSON解析失败，请手填 04_规则/rules.json")

    meta["phase"] = "picked"
    meta["pending_decisions"] = [
        f"抽查 {vp.name} 与 rules.json 后，跑 hermes_pipeline --chapter 1"]
    _save_meta(book, meta)
    bc.refresh_status(book)
    print(f"\n✅ 《{book}》闭环就绪：{final} → {vp} → hermes_pipeline.py --chapter 1")


def step_status(book: str) -> None:
    meta = _meta(book)
    print(f"《{book}》 phase = {meta.get('phase', '?')}")
    print(bc.status_path(book).read_text(encoding="utf-8")
          if bc.status_path(book).exists() else "（无 status.md）")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="总纲流水线")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p1 = sp.add_parser("new")
    p1.add_argument("--book", required=True)
    p1.add_argument("--idea", default="")
    p1.add_argument("--bench", default="")
    p2 = sp.add_parser("pick")
    p2.add_argument("--book", required=True)
    p2.add_argument("--cand", required=True, choices=list(CANDS))
    p2.add_argument("--chapters", type=int, default=10)
    p3 = sp.add_parser("status")
    p3.add_argument("--book", required=True)
    args = ap.parse_args()

    if args.cmd == "new":
        step_new(args.book, args.idea, args.bench)
    elif args.cmd == "pick":
        step_pick(args.book, args.cand, args.chapters)
    else:
        step_status(args.book)
    return 0


if __name__ == "__main__":
    sys.exit(main())
