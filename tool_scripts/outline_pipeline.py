# -*- coding: utf-8 -*-
"""
outline_pipeline.py — 新书总纲流水线（闭环入口②）

点子 → 调研 → 3版总纲PK → Critic打分 → 人工裁决
     → 卷一卷纲 + 规则回填 + 【独立世界观设定.md】→ 可写正文

状态机（写进 book.json 的 phase + 大纲目录里的候选文件，断点可续）：
    init → researching → drafted(3候选) → scored
         → picked(定稿+卷纲+世界观设定.md+rules.json)

2026-11-09 新增「独立世界观阶段」step_world_bible：取经 awesome-novel-agent
（设定独立阶段）/ NovelClaw（world_agent 专职、写作期只读）/ StoryMemory-Studio
（结构化 world bible）。由 setting_auditor 基于已选定的总纲定稿产出
01_大纲与规划/世界观设定.md，写正文时 bc.load_worldview 只读它。
book_context.worldview_path 已去掉跨书回退，杜绝新书串到旧书设定。

用法：
    python tool_scripts/outline_pipeline.py new    --book "书名" --idea "一句话点子" [--bench 龙族]
    python tool_scripts/outline_pipeline.py status --book "书名"
    python tool_scripts/outline_pipeline.py pick   --book "书名" --cand A [--chapters 10]
    python tool_scripts/outline_pipeline.py bible  --book "书名" [--force]   # 单独补世界观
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
import safe_io  # 原子写：中断不留残件（2026-11）

TOOL_DIR = Path(__file__).resolve().parent
PYTHON_EXE = sys.executable

CANDS = {"A": "强冲突快节奏：第一章就把主角逼到墙角，金手指带明确代价",
         "B": "悬疑慢热：世界观本身是谜面，读者和主角一起拼图",
         "C": "人物驱动：卖点是一群立得住的人，事件围绕关系网引爆"}

SYSTEM_CREATOR = (
    "你是顶级中文网文企划编辑。产出必须落地可写：拒绝空泛形容词，"
    "每个设定都要能直接指导章节写作。全程中文。")


# 设定问卷字段 → 给模型看的中文标签。全部可选，只渲染填了的。
SETTING_LABELS = [
    ("audience", "目标读者"),
    ("length", "篇幅规模"),
    ("chapterWords", "每章字数"),
    ("hooks", "核心爽点"),
    ("avoid", "绝对不要的"),
    ("protagonistWant", "主角想要什么"),
    ("protagonistLack", "主角缺什么"),
    ("style", "文风基调"),
    ("notes", "其他要求"),
]


def _settings_block(meta: dict) -> str:
    """把设定问卷渲染成 prompt 片段。

    没填任何一项时返回空串 —— 这样「默认全自动」路径的 prompt 与以前
    完全一致，不会因为加了问卷而改变不填时的行为。
    """
    st = meta.get("settings") or {}
    lines = []
    for key, label in SETTING_LABELS:
        v = st.get(key)
        if isinstance(v, (list, tuple)):
            v = "、".join(str(x) for x in v if x)
        if v and str(v).strip():
            lines.append(f"- {label}：{v}")
    if not lines:
        return ""
    return ("【作者已指定的设定（必须遵守，不要自行改写）】\n"
            + "\n".join(lines) + "\n")


def run_agent(agent: str, prompt: str, system: str = SYSTEM_CREATOR,
              temperature: float = 0.9, max_tokens: int = 8192,
              provider: str | None = None) -> str:
    """调一次 Agent。

    provider（2026-11-08）：把指定 provider 提到链首。并发跑多个独立任务
    （三版总纲 PK）时用它把请求分散到不同账号，避免单账号限流。
    """
    cmd = [PYTHON_EXE, str(TOOL_DIR / "codex_api_call.py"),
           "--agent", agent, "--system", system, "--prompt", prompt,
           "--temperature", str(temperature), "--max-tokens", str(max_tokens)]
    if provider:
        cmd += ["--provider", provider]
    r = subprocess.run(
        cmd,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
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
    # book.json 原子写：半截 JSON 会让所有脚本读崩
    safe_io.write_text_atomic(
        bc.meta_path(name), json.dumps(meta, ensure_ascii=False, indent=1),
        mark_complete=False)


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
    bible_p = bc.worldview_path(book)   # 01_大纲与规划/世界观设定.md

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
        "hasWorldBible": bible_p.exists(),
        "worldBibleExcerpt": head(bible_p, 400),
        "finalExcerpt": head(final_p, 600),
    }


# ── new：调研 + 3候选 + 打分 ────────────────────────────
def step_new(book: str, idea: str, bench: str, on_progress=None) -> None:
    """出三版总纲 + 评审。

    on_progress(pct, msg)：可选回调，插件用它显示细粒度进度。
    进度点：5%调研 → 15~70%三版候选（每版约 18%）→ 85%评审 → 100%
    """
    def tick(pct, msg):
        if on_progress:
            on_progress(pct, msg)
        print(f"  {msg}")

    meta = _meta(book)
    if idea:
        meta["one_line_idea"] = idea
    if bench:
        meta["benchmark"] = bench
    odir = bc.outline_dir(book)
    odir.mkdir(parents=True, exist_ok=True)

    # 1. 调研（失败不阻塞：没网/没key也能跑）
    tick(5, "联网调研同类题材")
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
        safe_io.write_text_atomic(
            odir / "调研笔记.md",
            f"# 调研笔记（自动）\n\n{research}\n")
        print("  调研笔记 ✓")
    except Exception as e:
        print(f"  调研跳过（{type(e).__name__}），继续")

    # 2. 三版总纲PK（并发）
    #
    # 并行建书（2026-11-08）：
    #   A/B/C 三个角度彼此完全独立，可以同时跑，不必串行等 3 次模型返回。
    #   参考开源项目的做法：只并行「无依赖」的创作任务，有依赖的
    #   （人物要服从世界观、大纲要服从人物）仍然串行 —— 不是为了快而并行。
    #
    #   三个候选分别绑定 agnes1 / agnes2 / agnes3 三个不同账号，
    #   既避免单账号短时间收到 3 个请求被限流，也让三版风格有差异。
    #
    # 安全重试（2026-11）：
    #   - 跳过条件是 safe_io.is_complete() 而不是 p.exists()。原来只看存在，
    #     被 SIGKILL 打断留下的空文件/半截文件会被当成「已完成」永久跳过，
    #     你拿到的候选是残的而且看不出来。
    #   - 模型返回空内容不落盘，避免制造新的残缺文件。
    #   - 原子写：先 .part 再改名，中断最多留 .part（可清理），不污染正式文件。
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # 候选 -> 专属账号（把三个并发请求分散到不同 agnes 账号）
    CAND_PROVIDER = {"A": "agnes1", "B": "agnes2", "C": "agnes3"}

    def build_prompt(cid: str, angle: str) -> str:
        # 主角名以问卷(book.json)为唯一权威。2026-11-09 修：以前 prompt 里
        # 完全没给主角名，模型自己编了一个（实测《剑悬诸天》问卷主角「林渊」，
        # 总纲却写成「陈铮」，rules.json 也跟着错）。现在锁死，并禁止改名。
        hero = meta.get("protagonist", "") or ""
        hero_line = (f"主角姓名（🔴 唯一权威，禁止改名、禁止另起别名、禁止用其他名字指代）：{hero}\n"
                     if hero else "主角姓名：作者未指定，请自行命名并在全文保持一致。\n")
        return f"""基于以下企划写一份【长篇小说总纲】（角度{cid}：{angle}）。

一句话点子：{meta.get('one_line_idea','')}
对标作品：{meta.get('benchmark','无')}
题材：{meta.get('genre','未指定')}
{hero_line}{_settings_block(meta)}读者调研摘要：
{research[:1500] or '（无）'}

必须包含，缺一不可：
1. 书名3个备选 + 一句话卖点（30字内）
2. 世界观规则表：力量体系分几级、每级的代价与限制（禁止无代价变强）
3. 主角：起点（他缺什么）、金手指（代价是什么）、欲望与恐惧。
   🔴 主角必须叫「{hero or '（你自行命名后全文一致）'}」，不得改名/换字/用别名。
4. 核心配角5人：各自欲望，不许是工具人（配角名字不得与主角同名）
5. 主线三卷：每卷核心冲突+主角代价+卷末反转
6. 前10章逐章一句话梗概（第1章必须有钩子）
7. 三条独创性声明：这份大纲哪里和市面上同类不同
直接输出正文，不要解释。"""

    drafts = {}
    todo = {}
    for cid, angle in CANDS.items():
        p = odir / f"总纲_候选{cid}.md"
        prev = safe_io.read_verified(p)
        if prev is not None:
            drafts[cid] = prev
            print(f"  候选{cid} 已存在且完整，跳过生成")
            continue
        if p.exists():
            print(f"  候选{cid} 存在但残缺（可能是上次中断），重新生成")
        todo[cid] = (p, angle)

    if todo:
        tick(15, f"并行写 {len(todo)} 版总纲（{'/'.join(todo)}，各用独立账号）")

        def gen_one(cid, p, angle):
            text = run_agent("creator", build_prompt(cid, angle),
                             temperature=0.9, provider=CAND_PROVIDER.get(cid))
            if not (text or "").strip():
                raise RuntimeError(f"候选{cid} 模型返回空内容，不落盘（可重试）")
            return cid, p, text

        errors = []
        with ThreadPoolExecutor(max_workers=len(todo)) as pool:
            futs = {pool.submit(gen_one, cid, p, angle): cid
                    for cid, (p, angle) in todo.items()}
            for fut in as_completed(futs):
                if fut.exception():
                    errors.append(f"候选{futs[fut]}: {fut.exception()}")
                    continue
                cid, p, text = fut.result()
                drafts[cid] = text
                safe_io.write_text_atomic(p, text)
                print(f"  候选{cid} ✓（{CAND_PROVIDER.get(cid)}）")
                tick(15 + len(drafts) * 18, f"候选{cid} 完成")
        if errors:
            raise RuntimeError("并行生成部分失败：\n  " + "\n  ".join(errors))

    meta["phase"] = "drafted"
    _save_meta(book, meta)

    # 3. Critic 打分
    score_p = odir / "总纲_评审报告.md"
    if safe_io.read_verified(score_p) is None:
        tick(85, "评审打分：六维评分 + 淘汰理由")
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
        if not (report or "").strip():
            raise RuntimeError("评审报告模型返回空内容，不落盘（可重试）")
        safe_io.write_text_atomic(
            score_p,
            f"# 总纲评审报告\n\n生成于 {datetime.now():%F %T}\n\n{report}\n")
    meta["phase"] = "scored"
    meta["pending_decisions"] = [
        f"阅读 {score_p.name}，跑 pick --cand A|B|C 定稿"]
    _save_meta(book, meta)
    print(f"\n三份候选与评审已就绪：{odir}")
    print(f"人审后执行: python tool_scripts/outline_pipeline.py pick "
          f'--book "{book}" --cand A')
    bc.refresh_status(book)


# ── pick：裁决 + 卷纲 + 规则回填 ────────────────────────
# ── 独立世界观阶段（2026-11-09 新增）──────────────────────────────
#
# 取经 awesome-novel-agent（设定是独立 setup 阶段/独立文件、作者确认）、
# NovelClaw（world_agent 专职、第0阶段生成后写作阶段只读）、
# StoryMemory-Studio（generate_world_bible 只输出结构化设定）：
# 世界观由独立的 setting_auditor 基于「已选定的总纲定稿」产出，落盘成
# 01_大纲与规划/世界观设定.md，之后写正文只读不写 —— 不让写总纲的 creator
# 顺带背这么多内容（用户担心的「一个 agent 无法产出这么多」）。
SYSTEM_WORLD_BIBLE = (
    "你是长篇小说的世界观设定编纂者。只做一件事：把已选定的总纲里"
    "关于世界规则的设定，整理成一份可直接指导章节写作的《世界观设定》。"
    "不写剧情、不写人物小传、不写章节大纲、不续写任何内容。"
    "严格基于给定总纲，禁止凭空新增主线/超自然设定/地名；总纲没写的"
    "细节标「待补」而不是编造。全程中文，只输出设定文档正文。")

WORLD_BIBLE_SECTIONS = [
    ("一、世界基础", "时代背景、地理格局、核心区域，以及这个世界的「一句话规则」"),
    ("二、力量体系", "能力/修炼/境界的完整分级，每级的代价与限制（禁止无代价变强）"),
    ("三、势力与组织", "主要势力、诉求、彼此关系；主角所属势力"),
    ("四、规则与禁忌", "硬性规则、不可违背设定、越界后果"),
    ("五、资源与道具", "关键资源/货币/道具及其归属规则"),
    ("六、核心概念与独有名词", "本书特有概念表（名词→定义），供全书统一用词"),
    ("七、对写作的硬约束", "给执笔 Agent 的 3-6 条：什么能写、什么绝不能写、用词红线"),
]


def step_world_bible(book: str, on_progress=None, force: bool = False) -> Path:
    """独立世界观阶段：基于总纲定稿产出 01_大纲与规划/世界观设定.md。

    - 只依赖「总纲_定稿.md」（必须由 step_pick 采用某版后生成），不碰候选/卷纲。
    - 用 setting_auditor agent 专职产出（与 NovelClaw 的 world_agent 同构）。
    - 幂等：文件已存在且通过 safe_io.read_verified 校验则跳过，可安全重跑。
      force=True 时忽略已有文件重新生成（作者改了总纲定稿后用）。
    - 结构化七段，末段是给执笔的硬约束；这样 hermes_pipeline 只读它就有世界观。

    返回写出的路径。缺定稿或模型返回空则抛错（不落半截文件）。
    """
    def tick(pct, msg):
        if on_progress:
            on_progress(pct, msg)
        print(f"  {msg}")

    odir = bc.outline_dir(book)
    final = odir / "总纲_定稿.md"
    src_text = safe_io.read_verified(final) if final.exists() else None
    if src_text is None:
        raise RuntimeError(
            "缺 总纲_定稿.md 或内容不完整：世界观设定必须先「采用某版总纲」。")

    out_path = bc.worldview_path(book)   # 书库/<书>/01_大纲与规划/世界观设定.md
    if not force:
        prev = safe_io.read_verified(out_path) if out_path.exists() else None
        if prev is not None:
            tick(95, "世界观设定已存在且完整，跳过生成")
            return out_path

    sections = "\n".join(
        f"## {title}\n（{desc}）" for title, desc in WORLD_BIBLE_SECTIONS)
    prompt = f"""基于下面已选定的《总纲定稿》，编纂一份《世界观设定》文档。

严格按以下七个章节输出（用「## 一、世界基础」这样的二级标题，逐章写，缺项写「待补」）：
{sections}

硬要求：
1. 只整理总纲里已有的世界规则，禁止新增总纲没写的设定/地名/主线；
2. 人名（尤其主角名）严格沿用总纲，禁止改名、禁止另起别名；
3. 「力量体系」必须写清每级代价（这是防止后续写崩的关键）；
4. 「对写作的硬约束」要具体可执行，别写空话；
5. 不要写正文、不要写人物对话、不要复述剧情梗概；
6. 直接输出设定文档，不要开场白、不要解释。

===== 总纲定稿 =====
{src_text[:9000]}
"""
    tick(80, "生成世界观设定（setting_auditor 专职，基于总纲定稿）")
    text = run_agent("setting_auditor", prompt, system=SYSTEM_WORLD_BIBLE,
                     temperature=0.3, max_tokens=8192)
    if not (text or "").strip():
        raise RuntimeError("世界观设定模型返回空内容，不落盘（可重试）")

    header = (f"# 《{book}》世界观设定\n\n"
              f"> 由独立世界观阶段基于 总纲_定稿.md 编纂，{datetime.now():%F %T}。\n"
              f"> 此文件是写正文时的上层约束（bc.load_worldview 读它）。"
              f"改设定请走 step_world_bible --force 或手工编辑本文件。\n\n")
    safe_io.write_text_atomic(out_path, header + text.strip() + "\n")
    tick(95, f"世界观设定 ✓ {out_path.name}（{len(text)} 字）")

    # 同步把 rules.json 的能力铁律补齐（若 step_pick 那步曾中断）
    _backfill_power_rules(book, text)
    return out_path


def _backfill_power_rules(book: str, bible_text: str) -> None:
    """把世界观设定里的「对写作的硬约束」摘进 rules.json.power_rules_md。

    step_pick 里的规则回填是另一次 LLM 调用，曾中断导致 realm_order 为空。
    这里用已产出的世界观文本补一个纯本地兜底（不再调模型），保证
    world_check 上线即有 teeth。realm_order 仍由 step_pick 的 JSON 回填负责。
    """
    rp = bc.rules_path(book)
    rules = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    if rules.get("power_rules_md", "").strip():
        return
    m = re.search(r"##\s*七、对写作的硬约束\s*(.*?)(?=\n##|\Z)",
                  bible_text, re.DOTALL)
    snippet = (m.group(1).strip() if m else "")[:800]
    if not snippet:
        return
    rules["power_rules_md"] = f"（来自世界观设定·对写作的硬约束）\n{snippet}"
    rules["_世界观回填"] = f"{datetime.now():%F}"
    safe_io.write_text_atomic(rp, json.dumps(rules, ensure_ascii=False, indent=1),
                              mark_complete=False)


def step_pick(book: str, cand: str, chapters: int,
              on_progress=None) -> None:
    """裁决某版 → 定稿 + 卷纲 + 规则回填 + 独立世界观设定。

    on_progress(pct, msg)：可选回调，插件用它显示细粒度进度。
    没有回调时（命令行直跑）就只是 print，行为不变。
    """
    def tick(pct, msg):
        if on_progress:
            on_progress(pct, msg)
        print(f"  {msg}")

    meta = _meta(book)
    odir = bc.outline_dir(book)
    src = odir / f"总纲_候选{cand}.md"
    src_text = safe_io.read_verified(src)
    if src_text is None:
        raise RuntimeError(
            f"候选{cand} 不存在或内容不完整（可能是上次中断留下的残件）。"
            f"请先重新生成总纲。")

    tick(20, f"写定稿：采用候选{cand}")
    final = odir / "总纲_定稿.md"
    safe_io.write_text_atomic(
        final,
        f"> 人工裁决采用候选{cand}，{datetime.now():%F %T}\n\n" + src_text)
    print(f"  总纲定稿 ✓ {final.name}")

    # 卷一卷纲（含前 chapters 章节拍）
    vp = odir / f"卷一_卷纲_前{chapters}章.md"
    if safe_io.read_verified(vp) is None:
        tick(35, f"生成卷纲：前 {chapters} 章节拍（调 router，较慢）")
        prompt = f"""根据以下总纲，细化【卷一卷纲】：
- 卷核心冲突一句话；
- 第1~{chapters}章逐章节拍：每章给【场景/出场人物/冲突/信息增量/章末钩子】五项，
  每章不超过120字，禁止写成段落散文；
- 卷内埋设伏笔清单（编号F001起，标注计划回收章）。

总纲：
{final.read_text(encoding='utf-8')[:6000]}"""
        volume_text = run_agent("router", prompt, temperature=0.6)
        if not (volume_text or "").strip():
            raise RuntimeError("卷纲模型返回空内容，不落盘（可重试）")
        safe_io.write_text_atomic(vp, volume_text)
        tick(60, f"卷纲 ✓ {vp.name}")
    else:
        tick(60, "卷纲已存在，跳过生成")

    # 规则回填（让 world_check 上线即有牙齿）
    rp = bc.rules_path(book)
    rules = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    # 主角名校正：无论规则是否回填过，都以问卷为准覆盖（修历史抽错的名字）。
    hero_meta = _meta(book).get("protagonist", "") or ""
    if hero_meta and rules.get("protagonist_name") != hero_meta:
        rules["protagonist_name"] = hero_meta
        safe_io.write_text_atomic(rp, json.dumps(rules, ensure_ascii=False, indent=1),
                                  mark_complete=False)
    if not rules.get("realm_order"):
        tick(70, "回填规则：境界表/主角/女角名单/能力铁律")
        # hero_meta 已在上面取好（主角名以问卷为准，不让模型从总纲再抽一次）
        prompt = f"""从总纲提取执行规则，只输出一个JSON对象（不要解释）：
{{"title":"书名","protagonist_pronoun":"他或她",
"female_names":["所有已知女性角色名"],
"realm_order":["力量等级从低到高全列表"],
"power_rules_md":"给执笔Agent的能力铁律3-6条，含代价/越级限制",
"worldview_forbidden":["本书世界观不该出现的词"]}}

注意：主角姓名由作者问卷锁定为「{hero_meta or '未指定'}」，JSON 里不需要 protagonist_name 字段。

总纲：
{final.read_text(encoding='utf-8')[:6000]}"""
        # 2026-11-09 加固：这次 LLM 调用曾超时抛异常，导致 step_pick 写完
        # 定稿+卷纲后中断、phase 没推进、rules 没回填（用户实测的半截状态）。
        # 规则回填是「锦上添花」不是闭环必需 —— 失败只告警，绝不阻断
        # 后面的世界观阶段与 phase 写入。后续可由 world-bible 本地兜底补。
        try:
            out = run_agent("setting_auditor", prompt, temperature=0.1)
            m = re.search(r"\{.*\}", out, re.DOTALL)
            if m:
                got = json.loads(m.group(0))
                rules.setdefault("characters", {})["protagonist_pronouns"] = {
                    "subject": got.get("protagonist_pronoun", "他"),
                    "forbidden": ["她" if got.get("protagonist_pronoun") == "他" else "他"]}
                # 主角名以问卷为唯一权威，不采用模型从总纲里抽的值（会编错）
                if hero_meta:
                    rules["protagonist_name"] = hero_meta
                rules["female_names"] = got.get("female_names", [])
                rules["realm_order"] = got.get("realm_order", [])
                if got.get("realm_order"):
                    rules["high_realm_pattern"] = "|".join(
                        re.escape(r) for r in got["realm_order"][-3:])
                # 不覆盖已有 power_rules_md（step_world_bible 已本地回填过）
                pr = got.get("power_rules_md", "")
                if pr and not rules.get("power_rules_md", "").strip():
                    rules["power_rules_md"] = pr
                rules.setdefault("worldview", {})[
                    "forbidden_terms"] = got.get("worldview_forbidden", [])
                rules["_回填自"] = f"{final.name} ({datetime.now():%F})"
                safe_io.write_text_atomic(
                    rp, json.dumps(rules, ensure_ascii=False, indent=1),
                    mark_complete=False)
                tick(90, "规则已回填（world_check 已带电）")
        except Exception as e:
            print(f"  ⚠ 规则回填失败（不阻断，继续世界观阶段）: {type(e).__name__}: {e}")

    # 独立世界观阶段（2026-11-09）：基于已选定的总纲定稿，专职产出
    # 世界观设定.md。放在规则回填之后、写 phase 之前 —— 中途失败时
    # phase 保持 scored，重跑本函数即可补齐（幂等）。
    tick(92, "进入独立世界观阶段")
    wb = step_world_bible(book, on_progress=on_progress)

    meta["phase"] = "picked"
    meta["pending_decisions"] = [
        f"抽查 {vp.name} / 世界观设定.md / rules.json 后，跑 hermes_pipeline --chapter 1"]
    _save_meta(book, meta)
    bc.refresh_status(book)
    print(f"\n✅ 《{book}》闭环就绪：{final} → {vp} → {wb.name} → hermes_pipeline.py --chapter 1")


def step_status(book: str) -> None:
    meta = _meta(book)
    print(f"《{book}》 phase = {meta.get('phase', '?')}")
    wb = bc.worldview_path(book)
    print(f"世界观设定.md: {'✓ ' + str(len(safe_io.read_verified(wb) or '')) + ' 字' if wb.exists() else '✗ 缺（采用总纲后自动生成）'}")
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
    p4 = sp.add_parser("bible", help="独立世界观阶段：基于总纲定稿生成 世界观设定.md")
    p4.add_argument("--book", required=True)
    p4.add_argument("--force", action="store_true", help="忽略已有文件重新生成")
    args = ap.parse_args()

    if args.cmd == "new":
        step_new(args.book, args.idea, args.bench)
    elif args.cmd == "pick":
        step_pick(args.book, args.cand, args.chapters)
    elif args.cmd == "bible":
        p = step_world_bible(args.book, force=args.force)
        print(f"世界观设定 → {p}")
    else:
        step_status(args.book)
    return 0


if __name__ == "__main__":
    sys.exit(main())
