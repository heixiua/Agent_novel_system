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


def _worldbook_block(book: str) -> str:
    """把「世界观设定.md」渲染成注入三版总纲 prompt 的锁死约束块。

    2026-11-10 方案 A：世界观是上游。若文件不存在，返回空串并让调用方
    自动补一次生成模式（step_world_bible），保证总纲生成前世界观必就位。
    """
    p = bc.worldview_path(book)
    text = safe_io.read_verified(p) if p.exists() else None
    if text is None:
        return ""
    return ("【世界观设定（🔴 上游锁死，最高优先级；总纲/卷纲/正文都必须在它框定的规则内生成，"
            "禁止改写【固定锁死设定】、禁止新增冲突设定）】\n"
            # 2026-11-10：9000 → 20000。用户实测母本 12997 字，旧上限把后 1/3
            # （人物骨架/三幕大纲/铁律）整段截掉了。母本是锁死约束，截断比多花
            # token 危险得多：模型看不到的部分会被自由发挥。
            + text[:20000] + "\n"
            "【以上世界观为锁死约束；下面的点子/问卷若与之冲突，以世界观为准】\n\n")


def run_agent(agent: str, prompt: str, system: str = SYSTEM_CREATOR,
              temperature: float = 0.9, max_tokens: int = 8192,
              provider: str | None = None, timeout: int | None = None) -> str:
    """调一次 Agent。

    provider（2026-11-08）：把指定 provider 提到链首。并发跑多个独立任务
    （三版总纲 PK）时用它把请求分散到不同账号，避免单账号限流。

    timeout（2026-11-10）：原来写死 600 秒。世界观上限提到 20000 字后，
    单次请求的 prompt 逼近 1.3 万字 + 要求 8192 token 输出，实测三版全部
    「timed out after 600 seconds」。改为按 prompt 长度自适应：
    基础 600s，每 2000 字 prompt 加 120s，上限 1800s。
    （用户实测 12997 字母本 → 约 600 + 6×120 = 1320s，足够。）
    """
    cmd = [PYTHON_EXE, str(TOOL_DIR / "codex_api_call.py"),
           "--agent", agent, "--system", system, "--prompt", prompt,
           "--temperature", str(temperature), "--max-tokens", str(max_tokens)]
    if provider:
        cmd += ["--provider", provider]

    if timeout is None:
        # 长 prompt 需要更长等待：600s 基线 + 每 2000 字符 +120s，封顶 1800s
        est = 600 + (len(prompt) // 2000) * 120
        timeout = min(max(est, 600), 1800)

    r = subprocess.run(
        cmd,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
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

    # pendingPick：是否有「比定稿更新」的候选等待裁决。
    #
    # 2026-11-10 修：之前插件只看到 hasFinal=true 就渲染「已定稿」视图，
    # 而定稿一旦存在就永远为真 —— 重新生成出的新候选被挡掉，
    # 用户看到的是旧定稿、以为"没生成/没让我选"。
    # 现在用 mtime 比较：# 候选比定稿新 → 有待裁决（应该显示选择卡）。
    def _mtime(p):
        try:
            return p.stat().st_mtime if p.exists() else 0
        except OSError:
            return 0

    final_mt = _mtime(final_p)
    newest_cand_mt = max((_mtime(odir / f"总纲_候选{c}.md") for c in CANDS), default=0)
    pending_pick = bool(newest_cand_mt and newest_cand_mt > final_mt)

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
        "pendingPick": pending_pick,          # ★ 有更新候选待裁决
        "candidatesNewer": pending_pick,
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

    # 0. 世界观前置（2026-11-10 方案 A）：生成总纲之前，世界观设定.md 必须就位。
    #    导入模式（外部 WorldBook 已放好）→ 跳过；生成模式（只有点子）→ 自动补一份。
    #    这样「世界观上游」对两种来源都成立，且不强制每次都开调研会话。
    if safe_io.read_verified(bc.worldview_path(book)) is None:
        tick(3, "世界观未就位 → 自动进入生成模式（worldbuilder 前置）")
        step_world_bible(book, on_progress=on_progress)
    else:
        tick(3, "世界观设定已就位（导入模式或已生成），作为上游锁死约束")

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

    # 候选 -> 专属账号：把并行请求分散到不同账号，避免全打同一个账号。
    #
    # 2026-11-10 修：原来写死 {"A":"agnes1","B":"agnes2","C":"agnes3"}，
    # 而链路已改成 "env:AGNES_API_KEY||..." 形式 —— `agnes1` 不在 providers 里，
    # force_first 被静默忽略，三个候选全部落到链首同一个账号，
    # 一个账号扛 3 个 1.3 万字请求 → 互相拖慢 → 全部 600s 超时。
    # 现在从**本 agent 的实际链路**里挑前 N 个不同的 provider 当分散目标，
    # 链路怎么配就跟怎么分散，不再写死账号名。
    def _spread_providers(agent_key: str, n: int) -> list:
        try:
            import yaml
            import codex_api_call as _c
            cfg = yaml.safe_load(
                (Path(__file__).resolve().parent.parent / "codex_api_config.yaml")
                .read_text(encoding="utf-8"))
            chain = _c.get_agent_chain(cfg, agent_key)
        except Exception:
            return []
        out = []
        for item in chain:
            key = str(item).split("||")[0]
            if key and key not in out:
                out.append(key)
            if len(out) >= n:
                break
        return out

    _spread = _spread_providers("creator", 3)
    CAND_PROVIDER = {cid: (_spread[i] if i < len(_spread) else None)
                     for i, cid in enumerate(("A", "B", "C"))}

    # 主角名先定下来（2026-11-10 修）：
    # 用户实测「投喂世界观后 3 个总纲的名字都不一样」。根因是 book.json 的
    # protagonist 为空（导入 WorldBook 时母本只给"身份锚"没给姓名），三版各自编名。
    # 现在：若为空，先让 creator 定一个名字并回写 book.json，三版强制同名。
    if not (meta.get("protagonist") or "").strip():
        tick(12, "主角姓名未指定 → 先定名（保证三版总纲同名）")
        try:
            named = run_agent(
                "creator",
                f"""为下面这本书起一个主角姓名（只输出姓名，2-3 个汉字，不要任何解释、
不要引号、不要多余文字）。

书名：《{book}》
题材：{meta.get('genre','未指定')}
一句话点子：{meta.get('one_line_idea','')[:200]}
{('【世界观要点】' + _worldbook_block(book)[:1200]) if _worldbook_block(book) else ''}
""",
                temperature=0.7, max_tokens=32)
            name = re.sub(r"[^\u4e00-\u9fa5]", "", named or "")[:3]
            if name:
                meta["protagonist"] = name
                _save_meta(book, meta)
                tick(14, f"主角姓名已定为「{name}」（已写入 book.json，三版共用）")
        except Exception as e:
            print(f"  ⚠ 定名失败（三版可能各自命名）: {e}")

    def build_prompt(cid: str, angle: str) -> str:
        # 主角名以问卷(book.json)为唯一权威。2026-11-09 修：以前 prompt 里
        # 完全没给主角名，模型自己编了一个（实测《剑悬诸天》问卷主角「林渊」，
        # 总纲却写成「陈铮」，rules.json 也跟着错）。现在锁死，并禁止改名。
        hero = meta.get("protagonist", "") or ""
        hero_line = (f"主角姓名（🔴 唯一权威，禁止改名、禁止另起别名、禁止用其他名字指代）：{hero}\n"
                     if hero else "主角姓名：作者未指定，请自行命名并在全文保持一致。\n")
        return f"""{_worldbook_block(book)}基于以下企划写一份【长篇小说总纲】（角度{cid}：{angle}）。
🔴 若有上方「世界观设定（上游锁死）」，总纲必须完全服从它，只在其框定的规则内
   编排剧情/人物/冲突；不得改写锁死设定、不得引入与之矛盾的世界规则。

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
            """生成一版。失败重试一次（换链首账号），仍失败则抛出。"""
            last = None
            for attempt in range(2):
                try:
                    text = run_agent("creator", build_prompt(cid, angle),
                                     temperature=0.9, provider=CAND_PROVIDER.get(cid))
                    if (text or "").strip():
                        return cid, p, text
                    last = "模型返回空内容"
                except Exception as e:            # noqa: BLE001 — 超时/限流都走重试
                    last = f"{type(e).__name__}: {e}"
                    if attempt == 0:
                        print(f"  候选{cid} 第 1 次失败（{last[:80]}），重试…")
            raise RuntimeError(f"候选{cid}: {last}")

        errors = []
        # 并发度 = 实际可用账号数（最多 3）。账号已经在上面分散好了，
        # 每个候选走自己的账号，互不抢带宽 —— 所以可以安全恢复 3 并发。
        # （之前收到 2 是因为 force_first 失效、三版全挤链首；根因已修。）
        _acct = [v for v in CAND_PROVIDER.values() if v]
        workers = max(1, min(len(_acct) or 1, len(todo), 3))
        with ThreadPoolExecutor(max_workers=workers) as pool:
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
        # 2026-11-10：部分失败不再整批丢弃 —— 已成功的候选已落盘、可读可评，
        # 只为缺失的候选报错。之前 raise 会让用户以为"全都没生成"，实际有产出。
        if errors:
            ok = len(drafts)
            msg = "生成不完整：\n  " + "\n  ".join(errors)
            if ok == 0:
                raise RuntimeError(msg)
            print(f"  ⚠ {msg}\n  （已有 {ok} 版可用：{'/'.join(drafts)}，可先读可先选）")

    meta["phase"] = "drafted"
    _save_meta(book, meta)

    # 3. Critic 打分
    score_p = odir / "总纲_评审报告.md"
    if safe_io.read_verified(score_p) is None:
        tick(85, "评审打分：六维评分 + 淘汰理由")
        if not drafts:
            raise RuntimeError("没有任何候选可评审（三版全部生成失败，请重试）")
        joined = "\n\n".join(
            f"=====候选{cid}=====\n{t[:4000]}" for cid, t in drafts.items())
        # 候选可能不足三版（有版本超时/失败）：明确告诉评审"只有这几版"，
        # 否则它会去点评不存在的候选、或把 RECOMMEND 指向空版本。
        have = "/".join(drafts)
        only_note = ("" if len(drafts) >= 3
                     else f"\n🔴 本次只有 {len(drafts)} 版可用（{have}），"
                          f"其余版本生成失败。只评这几版，RECOMMEND 只能从 {have} 里选。\n")
        prompt = f"""你是毒舌企划评审。给总纲按6维打分（每项10分）并给总分与淘汰理由：
①独创性（换个皮的套路=低分）②可写性（设定能否直接指导章节）③冲突引擎（不靠巧合能否持续供冲突）
④角色立体度⑤付费钩子密度⑥目标读者匹配。对标：{meta.get('benchmark','未指定')}
特别检查：力量体系有没有写明代价；前10章第1章有没有钩子；配角是否有独立欲望。
{only_note}
{joined}

输出格式：
每候选一段：分数表 + 致命伤（没有就写「无」）
最后一行必须：RECOMMEND: {have.replace('/', '|')}"""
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


# ── 世界观阶段（2026-11-10 重定为「上游」，方案 A）──────────────────
#
# 旧设计（2026-11-09）：世界观 = 从「已选定的总纲定稿」里提炼，是总纲的下游。
#   这与「外部 WorldBook 是世界观母本（固定锁死）」冲突 —— 用户 2026-11-10
#   指出「现在没有总纲，但是先有了世界观？路线乱了」。
# 新设计：世界观是**上层约束**，在生成三版总纲之前就位。两种来源都支持：
#   A 导入模式：import_world_book.py 把外部 md 规范化成 世界观设定.md（锁死）
#   B 生成模式：step_world_bible 从 book.json 的点子+题材+问卷生成（不依赖总纲）
# 之后 step_new 把世界观全文注入三版总纲 prompt，Creator 在锁死设定内写剧情。
# 取经：awesome-novel-agent（设定独立阶段）/ NovelClaw（world_agent 专职）
#      / StoryMemory-Studio（结构化 world bible）。
SYSTEM_WORLD_BIBLE = (
    "你是长篇小说的世界观设定编纂者。只做一件事：把「一句话点子+题材+设定问卷」"
    "扩写成一份可直接指导章节写作的《世界观设定》。"
    "不写剧情、不写人物小传、不写章节大纲、不续写任何内容。"
    "题材/主角以系统注入的「本书专属设定」为准；缺细节标「待补」而不是编造。"
    "全程中文，只输出设定文档正文。")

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
    """世界观阶段（生成模式·上游）：从 book.json 生成 世界观设定.md。

    2026-11-10 改为前置：只依赖 book.json（点子/题材/主角/问卷），**不依赖总纲**。
    世界观在生成三版总纲之前就位，之后 step_new 把它当锁死约束注入 prompt。

    - 用 worldbuilder agent 专职产出（与 NovelClaw 的 world_agent 同构）。
    - 幂等：文件已存在且通过 safe_io 校验则跳过；force=True 才重写。
    - 若世界观是「导入模式」放进去的（外部 WorldBook），本函数默认跳过，不覆盖锁死设定。

    返回写出的路径。模型返回空则抛错（不落半截文件）。
    """
    def tick(pct, msg):
        if on_progress:
            on_progress(pct, msg)
        print(f"  {msg}")

    out_path = bc.worldview_path(book)   # 书库/<书>/01_大纲与规划/世界观设定.md
    if not force:
        prev = safe_io.read_verified(out_path) if out_path.exists() else None
        if prev is not None:
            tick(95, "世界观设定已存在且完整，跳过生成（导入模式或已生成）")
            return out_path

    meta = _meta(book)
    sections = "\n".join(
        f"## {title}\n（{desc}）" for title, desc in WORLD_BIBLE_SECTIONS)
    prompt = f"""基于下面的建书设定，编纂一份《世界观设定》文档。

严格按以下七个章节输出（用「## 一、世界基础」这样的二级标题，逐章写，缺项写「待补」）：
{sections}

硬要求：
1. 力量体系必须写清每级代价（禁止无代价变强）；
2. 「对写作的硬约束」要具体可执行，别写空话；
3. 设定内部自洽，不写剧情/人物对话/章节大纲；
4. 直接输出设定文档，不要开场白、不要解释。

===== 建书设定 =====
- 书名：《{book}》
- 题材：{meta.get('genre', '未指定')}
- 主角：{meta.get('protagonist', '未指定')}
- 一句话点子：{meta.get('one_line_idea', '')[:600]}
- 对标：{meta.get('benchmark', '无')}
{_settings_block(meta)}
"""
    tick(80, "生成世界观设定（worldbuilder 专职，前置·不依赖总纲）")
    text = run_agent("worldbuilder", prompt, system=SYSTEM_WORLD_BIBLE,
                     temperature=0.3, max_tokens=8192)
    if not (text or "").strip():
        raise RuntimeError("世界观设定模型返回空内容，不落盘（可重试）")

    header = (f"# 《{book}》世界观设定\n\n"
              f"> 由世界观阶段（生成模式）基于建书设定编纂，{datetime.now():%F %T}。\n"
              f"> 此文件是写正文时的上层约束（bc.load_worldview 读它）；"
              f"生成三版总纲时作为锁死设定注入。改设定请走 --force 或手工编辑。\n\n")
    safe_io.write_text_atomic(out_path, header + text.strip() + "\n")
    tick(95, f"世界观设定 ✓ {out_path.name}（{len(text)} 字）")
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
    # 卷纲：定稿换了就必须重出。
    #
    # 2026-11-10 修（作家会话报告的真 bug）：原来只判「文件不存在」才生成，
    # 于是 pick 了新的候选后，旧卷纲（15:01，人物还是李莫/王执/赵九）一直
    # 留着不被替换，直接跑第1章会串人物。
    # 现在加「定稿比卷纲新 → 视为过期，重出」。
    vp = odir / f"卷一_卷纲_前{chapters}章.md"
    _vp_stale = False
    if vp.exists() and final.exists():
        try:
            _vp_stale = final.stat().st_mtime > vp.stat().st_mtime + 1
        except OSError:
            _vp_stale = False
    if _vp_stale:
        tick(34, "定稿已更新 → 旧卷纲过期，重出")
        print(f"  卷纲比定稿旧（{vp.name}），重出")
    if safe_io.read_verified(vp) is None or _vp_stale:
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

    # 主角名兜底（2026-11-10）：若 book.json 还没主角名，从**定稿全文**里抽一个，
    # 并回写 book.json + rules.json。修「三版各自编名、最后不知道谁是主角」。
    if not (meta.get("protagonist") or "").strip():
        final_text = final.read_text(encoding="utf-8")
        picked = ""
        # 按可靠性从高到低试多种写法（含「姓名：【固定锁死】陈疾」这种母本格式）
        for pat in (
            r"姓\s*名\s*[：:\*]{1,3}\s*[\*【\[]{0,3}\s*(?:【[^】]*】)?\s*[\*]*\s*([\u4e00-\u9fa5]{2,4})",
            r"主角姓名[：:]\s*[【\[（(]?[^】\]）)\n]{0,8}[】\]）)]?\s*[\*\s]*([\u4e00-\u9fa5]{2,4})",
            r"主角[^\n]{0,20}?[叫名是为][：:]?\s*[\*「“\"]*([\u4e00-\u9fa5]{2,3})",
        ):
            m = re.search(pat, final_text)
            if m and m.group(1) not in ("固定锁死", "锁死设定", "主角姓名", "待定"):
                picked = m.group(1)
                break
        if picked:
            meta["protagonist"] = picked
            _save_meta(book, meta)
            tick(65, f"主角名从定稿抽回：「{picked}」（已写入 book.json）")

    # 规则回填（让 world_check 上线即有牙齿）
    rp = bc.rules_path(book)
    rules = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    # 主角名校正：无论规则是否回填过，都以 book.json 为准覆盖（修历史抽错的名字）。
    hero_meta = _meta(book).get("protagonist", "") or ""
    if hero_meta and rules.get("protagonist_name") != hero_meta:
        rules["protagonist_name"] = hero_meta
        safe_io.write_text_atomic(rp, json.dumps(rules, ensure_ascii=False, indent=1),
                                  mark_complete=False)
    # 规则回填：同样要看「是否按这份定稿填过」。
    # 2026-11-10 修：原来 `if not rules.get("realm_order")` 一旦填过就永不更新，
    # 换了定稿后 rules 里的境界名/女角名单还停留在旧版（作家会话实测：
    # rules.json 18:06 vs 定稿 20:34）。改为：realm_order 缺失 **或** 定稿比
    # rules 新 → 重新回填。
    _rules_stale = False
    if rp.exists() and final.exists():
        try:
            _rules_stale = final.stat().st_mtime > rp.stat().st_mtime + 1
        except OSError:
            _rules_stale = False
    if _rules_stale and rules.get("realm_order"):
        tick(69, "定稿已更新 → 规则表过期，重新回填")
        print(f"  规则比定稿旧（{rp.name}），重新回填")
        rules.pop("realm_order", None)      # 触发下面重新生成
        rules.pop("power_rules_md", None)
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

    # 世界观校验（2026-11-10 方案 A）：世界观已在上游就位，这里**不再生成**。
    # 旧设计是「从总纲定稿提炼世界观」= 世界观当下游，与外部 WorldBook 母本冲突。
    # 现在只做兜底：万一上游缺失（老书迁移/手工删了），补一次生成模式，不让闭环断。
    wb = bc.worldview_path(book)
    if safe_io.read_verified(wb) is None:
        tick(92, "世界观缺失（上游未就位）→ 兜底补生成")
        step_world_bible(book, on_progress=on_progress)
    else:
        tick(92, "世界观设定已就位（上游锁死约束），跳过生成")

    # ── 卷弧规划（2026-11-10 新增 · P0）─────────────────────────────
    #
    # 为什么必须加这一层：
    #   原来层级是「世界观 → 总纲 → 卷纲(前10章节拍) → 单章」，没有「弧」。
    #   写到第 11 章之后就没有任何规划，agent 只知道"这一章写什么"，
    #   不知道"这 5-8 章要完成什么情绪任务" —— 于是每章独立发挥，
    #   开头结尾雷同、意象重复（《九曲锈河》8.4分≠满意的根因）。
    #
    # 参考 ainovel-cli 的「卷弧双层滚动规划」：
    #   初始只把第一卷切成若干弧（弧骨架：目标+章数+情绪走向），
    #   每弧写到跟前再展开详细章节。不自欺地一次规划 70 章。
    try:
        step_arc_plan(book, chapters=chapters, on_progress=on_progress)
    except Exception as e:                      # 弧规划失败不阻断主流程
        print(f"  ⚠ 卷弧规划失败（不阻断，可用 arc-plan 单独重跑）: {e}")

    meta["phase"] = "picked"
    meta["pending_decisions"] = [
        f"抽查 卷弧_V1 大纲 / {vp.name} / rules.json 后，跑 hermes_pipeline --chapter 1"]
    _save_meta(book, meta)
    bc.refresh_status(book)
    print(f"\n✅ 《{book}》闭环就绪：{final} → 卷弧_V1 → {vp} → {wb.name}")
    print(f"   下一步：hermes_pipeline.py --chapter 1")


# ── 卷弧规划（P0 · 2026-11-10）──────────────────────────────────────
#
# 层级：世界观 → 总纲 → 卷纲 → 【弧】 → 单章
#
# 为什么是「弧」而不是「更细的卷纲」：
#   卷纲回答"这一卷发生什么"，弧回答"这几章让读者感受到什么"。
#   前者是事件序列，后者是情绪工程 —— 后者才是决定"好不好看"的东西。
#   网文作者真实工作流也是先想"这一段我要写他从怕到敢"，
#   再拆成 5-8 章。直接拆章必然每章独立、互相重复。

ARC_SYSTEM = (
    "你是长篇小说的叙事架构师。任务：把一卷拆成若干【弧】（Arc）。"
    "每个弧 4-10 章，是一段完整的情绪旅程（有起点状态、有终点状态）。"
    "你不写正文章节，只输出结构化的弧规划文档。全程中文。"
    "严禁编造世界观里没有的设定；与世界观冲突时以世界观为准。")


def _arc_plan_path(book: str, volume: int = 1):
    return bc.outline_dir(book) / f"卷弧_第{volume}卷.md"


def step_arc_plan(book: str, volume: int = 1, chapters: int = 10,
                  on_progress=None, force: bool = False) -> Path:
    """把卷纲切成弧：弧目标 / 情绪走向 / 冲突阶梯 / 信息差 / 伏笔 / 钩子。

    幂等：已存在且非 force 时，只在它比定稿旧时才重出。
    """
    out = _arc_plan_path(book, volume)
    final = bc.outline_dir(book) / "总纲_定稿.md"
    volume_p = bc.outline_dir(book) / f"卷一_卷纲_前{chapters}章.md"

    stale = False
    if out.exists() and not force:
        try:
            newest_src = max(final.stat().st_mtime if final.exists() else 0,
                             volume_p.stat().st_mtime if volume_p.exists() else 0)
            stale = newest_src > out.stat().st_mtime + 1
        except OSError:
            stale = False
        if not stale:
            print(f"  卷弧已存在且未过期，跳过：{out.name}")
            return out

    # 注意：tick 是 step_pick/step_new 内部闭包，本函数独立调用时不存在，
    # 所以这里自己上报进度（on_progress 由调用方传入）。
    if on_progress:
        on_progress(94, "卷弧规划：把第一卷切成弧（情绪工程）")
    print("  卷弧规划：把第一卷切成弧（情绪工程）")

    volume_text = safe_io.read_verified(volume_p) or ""
    if not volume_text:
        raise RuntimeError(f"缺少卷纲 {volume_p.name}，无法做弧规划（请先 pick 总纲）")
    bible = safe_io.read_verified(bc.worldview_path(book)) or ""
    final_text = safe_io.read_verified(final) or ""

    prompt = f"""把下面这一卷拆成【若干弧】。

## 世界观锁死设定（摘要）
{bible[:6000]}

## 总纲定稿（摘要）
{final_text[:3000]}

## 卷纲（本卷的章节目录，弧必须覆盖它）
{volume_text[:6000]}

## 输出格式（严格遵守，每个弧一个二级标题）

# 第一卷 卷弧规划

## 弧 V1-A · <2-4字弧名>（第1-8章）
- **弧目标**：这一段的**状态变化**（从什么变成什么），一句话，必须可验证
- **情绪走向**：起点情绪 → 中段情绪 → 弧末情绪（用 3-5 个词，不要用"紧张"这种笼统词）
- **冲突阶梯**：本弧冲突分几层递进？每层是什么压力、靠什么升级
- **信息差设计**：读者知道什么而主角不知道？谁在瞒什么？何时给读者一个新信息
- **主角代价**：本弧他会失去什么（具体物件/关系/能力，不是"失去信心"）
- **本弧必须露/必须收的伏笔**：列出编号或明确描述（没有就写"无"）
- **弧内章节节奏建议**：哪几章是高压章、哪几章是呼吸章（给章号区间）
- **弧末钩子**：这一段结束时，读者最想知道什么？用一句话描述画面，不要用"接下来会怎样"
- **下一弧预告**：一句话，说明下一段要接什么

## 弧 V1-B · ...（第9-…章）
（同上格式，直到把卷纲覆盖完）

## 硬性要求
1. **弧必须覆盖卷纲里出现的所有章节**，区间连续不重叠、不留空
2. 每个弧 4-10 章（少于 4 章撑不起情绪旅程，多于 10 章读者会疲）
3. **弧与弧之间必须有状态跃迁**（A 弧末的状态 = B 弧初的状态，但整体是往前走）
4. 冲突阶梯必须是**递进**的（后一层比前一层更难，不能平行反复）
5. 信息差设计每弧至少一条新的（不能全书一个悬念用到底）
6. 只输出上述结构，不要解释、不要前言
直接输出正文。"""

    text = run_agent("router", prompt, system=ARC_SYSTEM, temperature=0.6,
                     max_tokens=4096)
    if not (text or "").strip():
        raise RuntimeError("卷弧规划模型返回空内容，不落盘（可重试）")

    safe_io.write_text_atomic(out, text, mark_complete=False)
    print(f"  ✓ 卷弧规划已保存：{out.name}（{len(text)} 字）")
    return out


def load_arc_for_chapter(book: str, chapter_num: int, volume: int = 1) -> str:
    """取「本章属于哪个弧」的那一段原文。

    hermes_pipeline 写细纲时调用：把本弧的目标/情绪走向/冲突阶梯/信息差/
    伏笔/钩子注入 prompt —— 这是让 agent 知道"这几章要干什么"的关键。
    找到弧就返回该弧全文，找不到返回空串（调用方负责告警）。
    """
    p = _arc_plan_path(book, volume)
    text = safe_io.read_verified(p)
    if not text:
        return ""
    # 按「## 弧 V1-X · 名称（第a-b章）」切块，找出覆盖本章的那块
    blocks = re.split(r"\n(?=##\s*弧\s)", text)
    for blk in blocks:
        m = re.match(r"##\s*弧\s*\S+\s*·\s*(.+?)（第\s*(\d+)\s*[-–~]\s*(\d+)\s*章）", blk)
        if not m:
            continue
        try:
            lo, hi = int(m.group(2)), int(m.group(3))
        except (TypeError, ValueError):
            continue
        if lo <= chapter_num <= hi:
            return blk.strip()
    return ""


def step_status(book: str) -> None:
    meta = _meta(book)
    print(f"《{book}》 phase = {meta.get('phase', '?')}")
    wb = bc.worldview_path(book)
    print(f"世界观设定.md: {'✓ ' + str(len(safe_io.read_verified(wb) or '')) + ' 字' if wb.exists() else '✗ 缺（应在生成总纲前就位：import-world-book 或 auto-world-bible）'}")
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
    # 卷弧规划（P0 · 2026-11-10）：把一卷切成弧
    p5 = sp.add_parser("arc-plan", help="卷弧规划：把卷纲切成若干弧（情绪工程）")
    p5.add_argument("--book", required=True)
    p5.add_argument("--volume", type=int, default=1)
    p5.add_argument("--chapters", type=int, default=10)
    p5.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if args.cmd == "new":
        step_new(args.book, args.idea, args.bench)
    elif args.cmd == "pick":
        step_pick(args.book, args.cand, args.chapters)
    elif args.cmd == "bible":
        p = step_world_bible(args.book, force=args.force)
        print(f"世界观设定 → {p}")
    elif args.cmd == "arc-plan":
        p = step_arc_plan(args.book, volume=args.volume,
                          chapters=args.chapters, force=args.force)
        print(f"卷弧规划 → {p}")
    else:
        step_status(args.book)
    return 0


if __name__ == "__main__":
    sys.exit(main())
