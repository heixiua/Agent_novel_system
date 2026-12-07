#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
world_check.py — 世界观合规检查工具（代码级，不依赖LLM）

从 novel_agents/pipeline.py 提取检查方法，封装为独立CLI脚本。
检查维度：性别一致性、世界观黑名单、情感总结、世界观合规、修为追踪、短句堆叠、叙事质量。

规则来源: novel_agents/rules.yaml

用法:
    python world_check.py --file "chapters/第05章.md"     # 检查指定章节
    python world_check.py --all                           # 检查所有章节
    python world_check.py --chapter 5                     # 按章节号检查
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402

from datetime import datetime
from typing import Optional

# —— 项目根目录 ——
PROJECT_ROOT = Path(__file__).resolve().parents[3]  # repo 根（扁平化后 01_代码/tool_scripts 直接挂 repo 下）
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))  # 01_引擎
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("world_check")

# 2026-11 修复：Windows 控制台默认 GBK，输出 emoji 直接 UnicodeEncodeError 崩溃，
# 本工具在 Windows 上从未完整跑通过。强制 stdout/stderr 用 UTF-8。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def load_rules(book: Optional[str] = None) -> dict:
    """加载规则配置 = 通用层(style_rules.py) + 书层(书库/<书>/04_规则/rules.json)。

    2026-11 多书化：书专属规则（主角、境界表、女角名单、能力铁律）已从代码
    搬进 book_context.load_rules()，world_check 不再认识任何具体书的专名。
    旧实现只认已删除的 novel_agents/rules.yaml，缺文件时返回 {}，
    导致黑名单/模板句/情感总结检查全部静默失效——喂「僵尸从手机里爬出来」
    报 0 问题。现在缺省回落到 style_rules.DEFAULT_RULES（纯 Python，零依赖）。

    Args:
        book: 书名；None=活动书。检查某本书的正文时传该书名。
    """
    try:
        return bc.load_rules(book)
    except Exception as e:
        logger.error("加载书籍规则失败(%s)，回退通用规则", e)
        try:
            from style_rules import DEFAULT_RULES
            return dict(DEFAULT_RULES)
        except ImportError:
            logger.error("style_rules.py 缺失，检查将退化，请恢复该文件")
            return {}


def load_female_character_names(book: Optional[str] = None) -> list:
    """已知女性角色名：书层 rules.json 优先，其次 style_locks 人物库。"""
    names = set(bc.load_rules(book).get("female_names", []) or [])
    if names:
        return list(names)

    # 兜底：从记忆库 style_locks / 事实库推（新书未回填规则时）
    for md in bc.style_locks_dir(book).glob("*.md") if bc.style_locks_dir(book).is_dir() else []:
        txt = md.read_text(encoding="utf-8")
        for m in re.finditer(r'###\s*(.+?)\n.*?(?:性别|身份).*?女', txt, re.DOTALL):
            names.add(m.group(1).strip())
    return list(names)


# ============================================================
# 检查方法（从 pipeline.py 提取）
# ============================================================

def _nearest_named_char(before_text: str, names: list) -> str:
    """在给定文本里找最近出现的具名角色（简易代词消解用）。"""
    best_pos, best_name = -1, ""
    for n in names:
        pos = before_text.rfind(n)
        if pos > best_pos:
            best_pos, best_name = pos, n
    return best_name


def check_gender_consistency(content: str, rules: dict, book: Optional[str] = None) -> list[dict]:
    """
    检查主角性别代词一致性（主角→规则里的代词，不许混用）。
    规则来源: 书层 rules.json → characters.protagonist_pronouns
              主角名来自 rules["protagonist_name"]（2026-11 多书化，不再写死）

    2026-11 两轮修复（原实现误报严重）：
      第一版只要句内有主角+「她」就报，完全不看「她」指谁——
        第4章「林渊走到桌前，她指了指对面的椅子」里的「她」其实是隔壁
        段落里的顾轻舟，被误报成主角性别错误，还会被自动改成「他」，
        真按它改就把人物写错了（dangerous auto_fix）。
      第二版做代词消解：往「她」之前 2 个段落内找最近的女性角色，
        找到就认定指她、不报。代价是漏报（真写错时若附近有女角会漏），
        但「不能改坏正文」优先于「不漏报」，且真正的性别硬伤通常出现在
        整段没有其他角色的独角戏里，照样能抓到。
    """
    issues = []
    char_rules = rules.get("characters", {})
    protagonist = rules.get("protagonist_name") or "主角"
    correct_pronoun = char_rules.get("protagonist_pronouns", {}).get("subject", "他")
    wrong_pronoun = "她" if correct_pronoun == "他" else "他"

    female_chars = load_female_character_names(book)
    known_names = sorted(set(female_chars) | {protagonist}, key=len, reverse=True)

    # 按段落切分，保留绝对偏移，便于回看前文
    paras, pos = [], 0
    for chunk in content.split("\n\n"):
        paras.append((pos, chunk))
        pos += len(chunk) + 2

    for idx, (p_start, para) in enumerate(paras):
        if protagonist not in para:
            continue

        for s in re.split(r'[。！？\n]', para):
            # 注意：分句后「她」那句往往已不含主角名（"林渊……。她抬起手"），
            # 所以不能要求同句有主角名，只要本段有主角即可。
            if wrong_pronoun not in s:
                continue

            cut_in_para = para.find(s) + s.index(wrong_pronoun)
            # 文档级代词消解：从正文开头扫到该代词处，取最近提到的具名角色。
            # 只用前两段窗口太窄——第5章「她跑到林渊面前」的小桃在前面好几段
            # 才露过名，会被误判成主角性别错误。
            window = content[:p_start + cut_in_para]

            # 代词消解：**只看女性角色**里谁的提及位置最靠后。
            #
            # 2026-11 修：原来把主角也放进 known_names，而 _nearest_named_char
            # 返回的是「窗口内位置最靠后的名字」。句子「林渊第一次见她的时候」
            # 里「林渊」就在「她」之前，于是 nearest = 林渊，被判定「附近无女性
            # 角色」——把明显指顾轻舟的「她」报成性别错误（第1章 7 处误报）。
            # 只拿 female_chars 去找最近，才不会让主角名把女性角色挤掉。
            nearest = _nearest_named_char(window, female_chars)
            if nearest:
                continue   # 窗口里最近提到的具名角色是女性 → 代词指她

            issues.append({
                "type": "gender_consistency",
                "severity": "P2",      # 需人工确认，不自动改正文
                "problem": f"{protagonist}与'{wrong_pronoun}'混用（附近无女性角色，需人工确认）",
                "context": s.strip()[:60],
                "fix": s.replace(wrong_pronoun, correct_pronoun).strip()[:60],
                "auto_fix": False,
            })

        # 书层 known_errors：{"错词": "正词"}，新书自带词条，不再写死沈师妹
        for wrong, right in (char_rules.get("known_errors") or {}).items():
            if wrong and wrong in para:
                issues.append({
                    "type": "gender_consistency",
                    "severity": "P1",
                    "problem": f"出现错词「{wrong}」（应为「{right}」）",
                    "context": para.strip()[:60],
                    "fix": para.replace(wrong, right).strip()[:60],
                    "auto_fix": True,
                })

    return issues


def check_punctuation(content: str, rules: dict) -> list[dict]:
    """标点规范检查（2026-11 新增）。

    用户实读定稿时发现「AI 乱用符号」：直角引号 146 次、方括号 40 次、
    Markdown 星号漏进正文、同一本书三套引号风格。

    分三级：
      P0 禁用字符（直角引号/方括号/波浪号）—— 可直接自动替换，出现即错
      P0 可疑模式（Markdown ** *** [] ... 连续感叹号）—— 需人工判断
      P2 破折号密度 —— 不硬禁，只报密度高与「单段3处以上」

    破折号为什么不硬禁：参考 awesome-novel-agent 的判定法——
    「删掉破折号及两侧内容，意思是否变模糊？不变则删」。
    合规的（后接动机/结果）该留，间注式冗余才删。所以只报密度，
    让人/审稿模型逐处判断，不做无脑删除。
    """
    issues = []
    punct = rules.get("punctuation") or {}
    if not punct:
        return issues

    cn = len(re.findall(r"[\u4e00-\u9fff]", content))
    kilo = max(cn / 1000.0, 0.001)

    # 1. 禁用字符：逐字符统计 + 给出可执行替换
    forbidden = punct.get("forbidden_chars") or {}
    for ch, repl in forbidden.items():
        cnt = content.count(ch)
        if cnt == 0:
            continue
        # 取第一处上下文
        idx = content.find(ch)
        issues.append({
            "type": "punctuation_forbidden_char",
            "severity": "P0",
            "problem": f"禁用符号「{ch}」出现 {cnt} 次（应改为「{repl}」）",
            "char": ch,
            "count": cnt,
            "replacement": repl,
            "context": content[max(0, idx - 18):idx + 18].replace("\n", " "),
            "auto_fix": True,
        })

    # 2. 可疑模式
    for pat, desc in (punct.get("suspicious_patterns") or []):
        try:
            hits = list(re.finditer(pat, content))
        except re.error:
            continue
        if not hits:
            continue
        m = hits[0]
        issues.append({
            "type": "punctuation_suspicious",
            "severity": "P0",
            "problem": f"{desc}（{len(hits)} 处）",
            "count": len(hits),
            "context": content[max(0, m.start() - 18):m.end() + 18].replace("\n", " "),
            "auto_fix": False,
        })

    # 3. 破折号：密度 + 单段聚集
    warn_per_kilo = punct.get("dash_per_kilo_warn", 2.0)
    dash_cnt = content.count("——")
    density = dash_cnt / kilo
    if density > warn_per_kilo:
        issues.append({
            "type": "dash_density",
            "severity": "P2",
            "problem": (f"破折号密度偏高：{dash_cnt} 处 / {density:.1f} 每千字"
                        f"（阈值 {warn_per_kilo}）。请逐处核对："
                        f"删掉后意思变模糊的保留，间注式冗余的改句号"),
            "count": dash_cnt,
            "density": round(density, 2),
            "auto_fix": False,
        })

    warn_per_para = punct.get("dash_per_paragraph_warn", 3)
    heavy = [(i, p) for i, p in enumerate(content.split("\n\n"))
             if p.count("——") >= warn_per_para]
    if heavy:
        i, p = heavy[0]
        issues.append({
            "type": "dash_cluster",
            "severity": "P2",
            "problem": (f"{len(heavy)} 个段落出现 {warn_per_para} 处以上破折号"
                        f"（疑似间注式冗余聚集）"),
            "count": len(heavy),
            "context": p[:80].replace("\n", " "),
            "auto_fix": False,
        })

    # 4. 去 AI 味句式 lint（2026-11-08 加，学 oh-story story-deslop）
    #    blocking 规则 → P1；advisory 规则 → P2。
    try:
        from style_rules import detect_ai_slop
        for h in detect_ai_slop(content):
            sev = "P1" if h["severity"] == "blocking" else "P2"
            issues.append({
                "type": "ai_slop",
                "rule": h["id"],
                "severity": sev,
                "problem": (f"AI 味句式「{h['id']}」"
                            f"{'（确定性拦截）' if h['severity'] == 'blocking' else '（按读感判断）'}"),
                "line": h["line"],
                "context": h["snippet"],
                "auto_fix": False,
            })
    except Exception:
        # 规则缺失不影响标点检查
        pass

    return issues


def check_rhythm(content: str, rules: dict) -> list[dict]:
    """节奏检查：句长/段落均匀度 + 主语省略（2026-11 新增）。

    参考 awesome-novel-agent 的「AI 均匀分布倾向」清单：
      - 句长均匀：长短句波动幅度小，很少 2-3 字超短句
      - 段落均匀：缺少极短短段（1-2 句）和极长段
      - 主语补全均匀：AI 几乎每句都补主语；真人中文大量省略

    量化的意义：这三项是「AI 味」里最容易测、读者也最容易察觉的部分。
    文风评价（8.4 分）是主观的，但这些是客观数字——变异系数低就是低。

    阈值来自实测基线（详见 style_rules.py 顶部注释），不是拍脑袋。
    """
    import statistics

    issues = []
    rh = rules.get("rhythm") or {}
    if not rh:
        return issues

    # ── 切句／切段（剥掉标题行与对话标记影响）────────────
    def _sentences(text: str) -> list:
        out = []
        for para in text.split("\n"):
            para = para.strip()
            if not para or para.startswith("#"):
                continue
            for s in re.split(r'(?<=[。！？…"])', para):
                s = s.strip()
                if len(s) >= 2:
                    out.append(s)
        return out

    def _paragraphs(text: str) -> list:
        out = []
        for blk in re.split(r"\n\s*\n", text):
            blk = blk.strip()
            if blk and not blk.startswith("#"):
                out.append(blk)
        return out

    def _cn(s: str) -> int:
        return len(re.findall(r"[\u4e00-\u9fff]", s))

    sents = [x for x in (_cn(s) for s in _sentences(content)) if x > 0]
    paras = [x for x in (_cn(p) for p in _paragraphs(content)) if x > 0]

    # ── 1. 句长波动 ─────────────────────────────────────
    # 门槛从 20 句降到 8 句：短样本也能测。
    # 实测参考项目的正反例（AI 10 句 / 真人 16 句）差异已经极大——
    # AI 变异系数 0.29、超短句 0%、代词开头 80%；真人 0.81 / 69% / 25%。
    # 要求 20 句会让这种明显样本被直接跳过，等于检查器对短章失效。
    if len(sents) >= 8:
        mean = statistics.mean(sents)
        sd = statistics.pstdev(sents)
        cv = sd / mean if mean else 0
        cv_min = rh.get("sentence_variation_min", 0.55)
        if cv < cv_min:
            issues.append({
                "type": "rhythm_flat",
                "severity": "P2",
                "problem": (f"句长过于均匀：均值 {mean:.1f} 字，"
                            f"变异系数 {cv:.2f}（下限 {cv_min}）。"
                            f"长短句要有明显波动：关键处用 2-4 字短句砸节奏，"
                            f"铺陈用 40+ 字长句"),
                "cv": round(cv, 2),
                "mean": round(mean, 1),
            })

        short_chars = rh.get("short_chars", 5)
        ultra = sum(1 for x in sents if x <= short_chars) / len(sents)
        ultra_min = rh.get("ultra_short_min", 0.10)
        if ultra < ultra_min:
            issues.append({
                "type": "rhythm_no_short",
                "severity": "P2",
                "problem": (f"超短句（≤{short_chars}字）占比仅 {ultra*100:.1f}%"
                            f"（建议 ≥{ultra_min*100:.0f}%）。"
                            f"缺少「砸下来」的短促句，读起来平"),
                "ratio": round(ultra, 3),
            })

        long_chars = rh.get("long_chars", 40)
        long_ratio = sum(1 for x in sents if x > long_chars) / len(sents)
        long_min = rh.get("long_min", 0.04)
        # 「没有长句」只在样本足够（>=25 句）时才算问题：
        # 短样本可能是刻意的碎片节奏（参考项目给的「真人碎节奏」正例
        # 就是 0% 长句却完全正确），报出来是误伤。
        if long_ratio < long_min and len(sents) >= 25:
            issues.append({
                "type": "rhythm_no_long",
                "severity": "P2",
                "problem": (f"长句（>{long_chars}字）占比仅 {long_ratio*100:.1f}%"
                            f"（网文常见 ≥{long_min*100:.0f}%）。"
                            f"缺少铺陈型长句，氛围描写撑不起来"),
                "ratio": round(long_ratio, 3),
            })

    # ── 2. 段落均匀度 ───────────────────────────────────
    if len(paras) >= 5:
        pmean = statistics.mean(paras)
        psd = statistics.pstdev(paras)
        pcv = psd / pmean if pmean else 0
        pcv_min = rh.get("para_variation_min", 0.60)
        # 段落变异系数同样需要足够样本：8 段以内的碎片节奏段落
        # 天然变异系数低（全是短段），报了是误伤。12 段起才判。
        if pcv < pcv_min and len(paras) >= 12:
            issues.append({
                "type": "rhythm_para_flat",
                "severity": "P2",
                "problem": (f"段落长度过于均匀：均值 {pmean:.0f} 字，"
                            f"变异系数 {pcv:.2f}（下限 {pcv_min}）。"
                            f"要有极短段（一句成段制造停顿）和较长段交替"),
                "cv": round(pcv, 2),
                "mean": round(pmean, 1),
            })

        tiny = sum(1 for x in paras if x <= 15) / len(paras)
        tiny_min = rh.get("para_extreme_missing_ratio", 0.08)
        if tiny < tiny_min:
            issues.append({
                "type": "rhythm_para_no_tiny",
                "severity": "P2",
                "problem": (f"极短段（≤15字）占比仅 {tiny*100:.1f}%"
                            f"（建议 ≥{tiny_min*100:.0f}%）。"
                            f"缺一句成段的停顿感"),
                "ratio": round(tiny, 3),
            })

    # ── 3. 主语省略率（AI 味最明显的指标）──────────────
    pronoun_max = rh.get("pronoun_adjacent_max", 0.15)
    run_max = rh.get("pronoun_run_max", 3)

    narr_total = 0
    pron_start = 0
    longest_run = 0
    run_sample = []
    for para in _paragraphs(content):
        cur_run = []
        for s in _sentences(para):
            s = s.strip()
            if not s:
                continue
            # 对话句不算（对话里主语省略是另一套规则）
            if s[0] in '"“「':
                cur_run = []
                continue
            narr_total += 1
            if re.match(r"^[他她它]", s) and not re.match(r"^[他她它][们]?[，。！？]", s):
                pron_start += 1
                cur_run.append(s)
                if len(cur_run) > longest_run:
                    longest_run = len(cur_run)
                    run_sample = cur_run[-run_max:]
            else:
                cur_run = []

    if narr_total >= 10:
        ratio = pron_start / narr_total
        # 比例阈值要足够样本（>=30 叙述句）才可靠：
        # 10 句里 3 句代词开头就是 30%，但在短样本里这很正常。
        # 短样本只靠「连续成串」这个强信号判断（见下）。
        if ratio > pronoun_max and narr_total >= 30:
            issues.append({
                "type": "rhythm_pronoun_heavy",
                "severity": "P2",
                "problem": (f"叙述句以「他/她/它」开头的占 {ratio*100:.1f}%"
                            f"（上限 {pronoun_max*100:.0f}%）。"
                            f"中文真人写作大量承前省略主语，"
                            f"每句都补主语是最典型的 AI 腔"),
                "ratio": round(ratio, 3),
                "count": pron_start,
                "total": narr_total,
            })
        if longest_run >= run_max:
            issues.append({
                "type": "rhythm_pronoun_run",
                "severity": "P2",
                "problem": (f"连续 {longest_run} 句都以代词开头（上限 {run_max}），"
                            f"主语补全成瘾。示例："
                            + " / ".join(x[:18] for x in run_sample)),
                "run": longest_run,
            })

    return issues


def check_imagery(content: str, rules: dict, chapter_num: int = 0,
                  prev_tails: list | None = None) -> list[dict]:
    """意象打卡检测（2026-11-07 新增）。

    用户实读发现「每一章的开头和结尾都高度相似」。实测 1-5 章：
      第1章结尾：河底埋着神骨 / 尝到铁锈味
      第2章结尾：河底埋着神骨，地下埋着秘密 / 摸着稳定剂
      第5章结尾：铁锈味 / 这就够了
    章节间意象集合 Jaccard 相似度高达 0.85。

    根因是 prompt 里写着「每章至少3个意象」「强制复用」，Writer 交差式打卡。
    prompt 已修（改成"按需取，可以不用"），这里做代码兜底：

      1. 章首/章尾 120 字内出现 ≥2 个不同意象 → 位置打卡
      2. 同一意象单章 >4 次 → 刷次数
      3. 与前 2 章结尾的意象完全相同 → 连续章尾同款

    prev_tails: [(章号, 结尾文本), ...]，供第3项比对。
    """
    issues = []
    img_cfg = rules.get("imagery") or {}
    if not img_cfg:
        return issues

    words = img_cfg.get("words") or []
    if not words:
        return issues

    window = img_cfg.get("edge_window", 120)
    max_per = img_cfg.get("max_per_chapter", 4)
    hit_warn = img_cfg.get("edge_hit_warn", 2)

    # ── 1. 章首位置打卡 ────────────────────────────────
    head = content[:window]
    head_hits = [w for w in words if w in head]
    if len(head_hits) >= hit_warn:
        issues.append({
            "type": "imagery_head_checkin",
            "severity": "P1",
            "problem": (f"章首 {window} 字内出现 {len(head_hits)} 个意象"
                        f"（{('、'.join(head_hits))}）——这是「意象开场打卡」。"
                        f"开篇应该是剧情/动作/对话，把读者直接带进冲突，"
                        f"而不是先铺一层意象"),
            "hits": head_hits,
            "context": head[:70].replace("\n", " "),
        })

    # ── 2. 章尾位置打卡 ────────────────────────────────
    tail = content[-window:]
    tail_hits = [w for w in words if w in tail]
    if len(tail_hits) >= hit_warn:
        issues.append({
            "type": "imagery_tail_checkin",
            "severity": "P1",
            "problem": (f"章尾 {window} 字内出现 {len(tail_hits)} 个意象"
                        f"（{('、'.join(tail_hits))}）——这是「意象收束打卡」。"
                        f"收尾该留悬念钩子（一个未完成的动作/一句没说完的话），"
                        f"不是把意象再摆一遍"),
            "hits": tail_hits,
            "context": tail[-70:].replace("\n", " "),
        })

    # ── 3. 单意象刷次数 ────────────────────────────────
    for w in words:
        c = content.count(w)
        if c > max_per:
            issues.append({
                "type": "imagery_overuse",
                "severity": "P2",
                "problem": (f"意象「{w}」全章出现 {c} 次（上限 {max_per}）。"
                            f"超过就是刷次数，每一次出现都会削弱它"),
                "word": w,
                "count": c,
            })

    # ── 4. 与前几章结尾重复 ────────────────────────────
    if prev_tails:
        # 只看意象组合是否相同，不看文字
        for prev_ch, prev_text in prev_tails[-2:]:
            prev_hits = {w for w in words if w in prev_text[-window:]}
            shared = set(tail_hits) & prev_hits
            if len(shared) >= hit_warn:
                issues.append({
                    "type": "imagery_tail_repeat",
                    "severity": "P1",
                    "problem": (f"本章结尾与第{prev_ch}章结尾用了同一批意象"
                                f"（{('、'.join(sorted(shared)))}）。"
                                f"读者会立刻感觉到「又是这套」。"
                                f"换一种收束方式，或者干脆不用意象"),
                    "withChapter": prev_ch,
                    "shared": sorted(shared),
                })

    return issues


def check_forbidden_terms(content: str, rules: dict) -> list[dict]:
    """
    检查世界观黑名单（僵尸/鬼魂/幽灵/系统/手机等）。
    规则来源: rules.yaml → worldview.forbidden_terms + worldview.modern_forbidden
    """
    issues = []
    worldview_rules = rules.get("worldview", {})
    forbidden = worldview_rules.get("forbidden_terms", [])
    modern_forbidden = worldview_rules.get("modern_forbidden", [])

    all_forbidden = forbidden + modern_forbidden

    for term in all_forbidden:
        if term in content:
            positions = []
            idx = content.find(term)
            while idx != -1:
                start = max(0, idx - 20)
                end = min(len(content), idx + len(term) + 20)
                positions.append(content[start:end].replace('\n', ' '))
                idx = content.find(term, idx + 1)

            count = len(positions)
            category = "worldview_forbidden" if term in forbidden else "modern_forbidden"
            issues.append({
                "type": "forbidden_term",
                "severity": "P0" if term in forbidden else "P1",
                "category": category,
                "problem": f"禁止术语「{term}」出现{count}次",
                "term": term,
                "count": count,
                "contexts": positions[:3],
            })

    return issues


def check_emotional_summaries(content: str, rules: dict) -> list[dict]:
    """
    检查旁白式情感总结（"恐惧过后，是……"等）。
    规则来源: rules.yaml → style.forbidden_emotional_summaries
    """
    issues = []
    style_rules = rules.get("style", {})
    patterns = style_rules.get("forbidden_emotional_summaries", [])

    if not patterns:
        patterns = [
            r'恐惧过后[，,].*?[。.]',
            r'心中涌起.*?[。.]',
            r'一股.*?涌上心头',
            r'那种被.*?的.*?[。.]',
            r'一份.*?比.*?更重',
        ]

    for pattern in patterns:
        matches = re.findall(pattern, content)
        for m in matches:
            issues.append({
                "type": "emotional_summary",
                "severity": "P2",
                "problem": f"旁白式情感总结",
                "pattern": pattern,
                "match": m[:50],
            })

    return issues


def check_worldview_compliance(content: str, rules: dict) -> list[dict]:
    """
    检查世界观合规（灵根/灵力/修仙术语）。
    规则来源: rules.yaml → worldview
    """
    issues = []

    # 检查现代词替换
    term_replacements = rules.get("worldview", {}).get("term_replacements", {})
    for modern, ancient in term_replacements.items():
        if modern in content:
            count = content.count(modern)
            issues.append({
                "type": "modern_term",
                "severity": "P2",
                "problem": f"现代用语「{modern}」出现{count}次，建议替换为「{ancient}」",
                "term": modern,
                "suggestion": ancient,
                "count": count,
            })

    # 检查禁用模板词
    forbidden_patterns = rules.get("style", {}).get("forbidden_patterns", [])
    for fp in forbidden_patterns:
        if fp in content:
            count = content.count(fp)
            issues.append({
                "type": "forbidden_pattern",
                "severity": "P2",
                "problem": f"禁用模板词「{fp}」出现{count}次",
                "term": fp,
                "count": count,
            })

    return issues


def check_cultivation_tracking(content: str, chapter_num: int, rules: dict) -> list[dict]:
    """
    检查修为追踪（每章必须有修为标注）。
    2026-11 多书化：境界词表来自书层 rules["realm_order"]，
    不再写死七阶专名，新书只要回填 rules.json 就自动生效。
    """
    issues = []

    realm_order = rules.get("realm_order") or []
    if realm_order:
        # 每个等级名按「」拆分再取主词根，兼容「第一阶·失语」这类写法
        cultivation_patterns = [r'(' + '|'.join(re.escape(r) for r in realm_order) + r')']
        roots = {r.split("·")[-1] for r in realm_order if "·" in r}
        if roots:
            cultivation_patterns.append(
                r'(' + '|'.join(re.escape(r) for r in roots) + r')')
    else:
        cultivation_patterns = []

    # 主角所在段落
    protagonist = rules.get("protagonist_name") or "主角"
    paragraphs = content.split("\n\n")
    has_explicit = False
    for para in paragraphs:
        if protagonist in para:
            for pattern in cultivation_patterns:
                if re.search(pattern, para):
                    has_explicit = True
                    break
            if has_explicit:
                break

    if not has_explicit:
        # 全文扫描
        for pattern in cultivation_patterns:
            if re.search(pattern, content):
                has_explicit = True
                break

    # 没有境界体系的书（新手书未定力量等级）不做此项检查
    if not cultivation_patterns:
        return issues

    if not has_explicit:
        # 检查是否处于未修炼阶段
        not_cultivating = [
            r'未修炼', r'凡人', r'杂役', r'丹田.*空', r'未觉醒',
            r'还未.*共鸣', r'.*尚未激活', r'.*未激活',
        ]
        is_not_cultivating = any(re.search(p, content) for p in not_cultivating)

        if is_not_cultivating:
            issues.append({
                "type": "cultivation_missing",
                "severity": "P2",
                "problem": f"第{chapter_num}章主角尚未开始修炼（无修为标注属正常）",
                "chapter": chapter_num,
            })
        else:
            # 2026-11 降级 P0→P1：日常章/情感章本来就可能不提修为，
            # 定稿第5章即如此（全文「阶」只出现1次）。判 P0 会阻断正常生产，
            # 但完全不管又会漏掉真断层，故保留为 P1 提示让审稿人过目。
            issues.append({
                "type": "cultivation_missing",
                "severity": "P1",
                "problem": f"第{chapter_num}章未标注主角修为（日常章可忽略）",
                "chapter": chapter_num,
            })

    # 战力预警：跨境界交互（高阶词同样来自书层规则）
    combat_rules = rules.get("combat", {})
    high_pat = rules.get("high_realm_pattern") or ""
    if high_pat:
        high_level = re.findall(
            rf'({high_pat}).*?({re.escape(protagonist)}|他|她|主角)', content)
        if high_level:
            cross_max = combat_rules.get("cross_realm_max_layers", 0)
            if cross_max == 0:
                issues.append({
                    "type": "combat_warning",
                    "severity": "P0",
                    "problem": f"第{chapter_num}章涉及高阶修炼者与主角交互，规则要求不可越大境界对战",
                    "chapter": chapter_num,
                })

    return issues



def _dialogue_ratio_of(text: str):
    """返回 (引号内中文占比%, 全章中文字数)。"""
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    if not cjk:
        return 0.0, 0
    quoted = "".join(re.findall(r"“([^”]*)”", text)) + "".join(re.findall(r'"([^"]*)"', text))
    return len(re.findall(r"[\u4e00-\u9fff]", quoted)) / cjk * 100, cjk


def _arc_span(book, chapter):
    """从卷弧文件找本章所属弧，返回 (起章, 讫章, 弧名)；无文件或找不到返回 None。"""
    if not book or not chapter:
        return None
    base = PATHS.library / book / "outlines"
    if not base.is_dir():
        return None
    for p in sorted(base.rglob("卷弧_*.md")):
        try:
            t = p.read_text(encoding="utf-8")
        except Exception:
            continue
        for m in re.finditer(
                r"^##\s*弧\s*([A-Za-z0-9\-]+)\s*[·・]\s*([^（(]*)[（(]\s*第\s*(\d+)\s*[-—~至]\s*(\d+)\s*章",
                t, re.M):
            a, b = int(m.group(3)), int(m.group(4))
            if a <= chapter <= b:
                return a, b, f"弧{m.group(1)}《{m.group(2).strip()}》"
    return None


def _chapter_text(book, n):
    bd = PATHS.library / book / "chapters"
    for p in (bd / "定稿归档" / ("第%02d章.md" % n),
              bd / ("第%02d章.md" % n),
              bd / "定稿归档" / ("第%02d章_最终定稿.md" % n)):
        if p.exists():
            try:
                return p.read_text(encoding="utf-8")
            except Exception:
                return ""
    return ""


def check_dialogue_ratio(content: str, book=None, chapter=None) -> list:
    """对话占比检查（2026-11-23 改口径：按弧均值，不再逐章卡 20%）。

    原判据 <15% P0 / 15–20% P1 / ≥20% 通过，是 2026-11-15 为「第4章只有 5.1%」定的
    （见下方原注释）。实际后果：第3/4/5/7 章全部贴在 20.0–21.2%，作家为了过线硬凑对话。
    第4章在弧 V1-A 里是「代价」位、本质是抄经独角戏，却被逼着让王劭陪聊——
    这就是出资人说的「每一章对话都很傻」。
    irony 范式写的是「对话 25%」，那是**成分占比**，不是每章下限；而且没有上限判据，
    第6章 41.77% 照样通过。

    改为以 5 章一弧为单位算均值：<15% P0 / 15–20% P1 / ≥20% 通过 / >35% P2（对话过载）。
    单章不再设下限 —— 独角戏章可以低，群戏章可以高，弧内自己平衡。
    找不到卷弧文件时回落逐章旧口径，并在文案里标明「未找到卷弧」。
    """
    r_self, cjk = _dialogue_ratio_of(content)
    if cjk < 200:
        return []

    # 2026-11-23 阶段4：按书定基线，取消全局20%硬下限。
    # 三本神作对白占比12.1%-32.1%（跨3倍），全局下限会把那年那蝉式12%写法判死。
    # books.json 每本配 dialogue_baseline {target, tolerance}，偏离才报P2（提示级）。
    try:
        import json as _j
        _cfgp = PATHS.books_json
        _cfg = _j.loads(_cfgp.read_text(encoding="utf-8"))
        _bl = (_cfg.get("books", {}).get(book or "") or {}).get("dialogue_baseline")
        if _bl:
            tgt, tol = float(_bl.get("target", 20)), float(_bl.get("tolerance", 8))
            diff = r_self - tgt
            low = tgt - tol
            high = tgt + tol
            # 2026-11-27 修（出资人：「越修越烂」实证）：
            # 原来低于下限只报 P2，而 P2 只在超 20 条时才拦 → 等于不拦。
            # 实测第3章对白 7.1%（基线 34±12，下限 22%），越界 15 个百分点仍「可放行」，
            # 而这一章正是段落腰斩、叙述顶掉对白最严重的一章。
            # 对白是"戏"的载体：掉到下限的一半以下 = 这场戏没有人在说话，
            # 只剩作者交代。判 P1 硬拦（不是提示）。
            if r_self < low:
                below = low - r_self
                # 低于下限的一半以内：P1；跌破下限的一半（即不足下限的 50%）：P0（不可放行）
                severity = "P0" if r_self < low * 0.5 else "P1"
                return [{"type": "dialogue_ratio", "severity": severity,
                         "problem": (f"对白占比 {r_self:.1f}%，低于本书基线下限 {low:.0f}%"
                                     f"（基线 {tgt:.0f}%±{tol:.0f}%，差 {below:.1f} 个百分点）："
                                     f"本章缺有来有回的争执，戏被叙述顶掉了。"),
                         "ratio": round(r_self, 1), "baseline_low": round(low, 1),
                         "severity_note": "2026-11-27 起低于基线下限为硬拦，不再只提示"}]
            if r_self > high:
                direction = "偏高（对话过载，情节靠人嘴推）"
                return [{"type": "dialogue_ratio", "severity": "P2",
                         "problem": f"对白占比 {r_self:.1f}%，本书基线 {tgt:.0f}%±{tol:.0f}%，{direction}。",
                         "ratio": round(r_self, 1)}]
            return []  # 在本书基线内，不报
    except Exception:
        pass  # 读不到配置就回落下面的旧口径

    span = _arc_span(book, chapter)
    if span:
        a, b, label = span
        ratios = []
        for n in range(a, b + 1):
            t = content if n == chapter else _chapter_text(book, n)
            if not t:
                continue
            r, c = _dialogue_ratio_of(t)
            if c >= 200:
                ratios.append(r)
        if len(ratios) >= 2:
            avg = sum(ratios) / len(ratios)
            detail = (f"{label}（第{a}-{b}章，{len(ratios)}章实测）均值 {avg:.1f}%｜本章 {r_self:.1f}%")
            if avg < 15:
                return [{"type": "dialogue_ratio", "severity": "P0",
                         "problem": f"本弧对话占比均值仅 {avg:.1f}%（<15%）：整弧通篇叙述、缺争执。{detail}",
                         "ratio": round(avg, 1)}]
            if avg < 20:
                return [{"type": "dialogue_ratio", "severity": "P1",
                         "problem": f"本弧对话占比均值 {avg:.1f}%（<20%）：弧内缺有来有回的争执。{detail}",
                         "ratio": round(avg, 1)}]
            if avg > 35:
                return [{"type": "dialogue_ratio", "severity": "P2",
                         "problem": f"本弧对话占比均值 {avg:.1f}%（>35%）：对话过载，情节靠人嘴推进。{detail}",
                         "ratio": round(avg, 1)}]
            return []
    # 回落：无卷弧可依时按单章旧口径，文案标明
    if r_self < 15:
        return [{"type": "dialogue_ratio", "severity": "P0",
                 "problem": f"对话占比仅 {r_self:.1f}%（未找到卷弧，按单章口径判；<15%）：通篇叙述，缺争执。",
                 "ratio": round(r_self, 1)}]
    if r_self < 20:
        return [{"type": "dialogue_ratio", "severity": "P1",
                 "problem": f"对话占比 {r_self:.1f}%（未找到卷弧，按单章口径判；<20%）：弧内缺争执。",
                 "ratio": round(r_self, 1)}]
    return []

def check_short_lines(content: str) -> list[dict]:
    """发现并报告短句堆叠。"""
    issues = []
    lines = content.split("\n")
    short_count = 0
    short_examples = []

    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("*"):
            continue
        has_quote = any(q in s for q in ['"', '"', "'", "“", "”"])
        cn = sum(1 for c in s if '\u4e00' <= c <= '\u9fff')
        if cn <= 15 and not has_quote and cn > 0:
            short_count += 1
            if len(short_examples) < 5:
                short_examples.append(s[:40])

    if short_count > 0:
        issues.append({
            "type": "short_lines",
            "severity": "P2",
            "problem": f"检测到{short_count}处短句堆叠（≤15汉字且非对话）",
            "count": short_count,
            "examples": short_examples,
        })

    return issues


def check_narrative_quality(content: str, chapter_num: int) -> list[dict]:
    """
    叙事质量检查（非硬错误，评估"好不好看"）。

    检查维度：
    1. AI模板句检测 (P1)
    2. 节奏平坦检测 (P2)
    3. 感官锚点密度检测 (P2)
    4. 人物区分度检测 (P2)
    5. 开篇钩子检测 (P1)
    """
    issues = []

    # ================================================================
    # 1. AI模板句检测 (P1)
    # ================================================================
    ai_template_phrases = [
        "心中五味杂陈", "心中一震", "心中涌起", "面色惨白如纸", "面色苍白", "脸色一僵",
        "嘴角勾起一抹弧度", "嘴角微扬", "眼中闪过一丝异色", "眸光幽深", "眸光一凝",
        "冥冥之中", "仿佛从未存在", "一切才刚刚开始",
        "一股", "涌上心头", "那种被",
    ]
    # 需要完整匹配的短语（精确匹配）
    exact_phrases = [
        "心中五味杂陈", "心中一震", "心中涌起", "面色惨白如纸", "面色苍白", "脸色一僵",
        "嘴角勾起一抹弧度", "嘴角微扬", "眼中闪过一丝异色", "眸光幽深", "眸光一凝",
        "冥冥之中", "仿佛从未存在", "一切才刚刚开始",
    ]
    # 需要组合匹配的模式（"一股XX涌上心头"、"那种被XX的感觉"、"非X乃Y"）
    combo_patterns = [
        (r'一股.{0,10}涌上心头', "一股XX涌上心头"),
        (r'那种被.{0,10}的.{0,5}', "那种被XX的感觉"),
        (r'非.{1,5}乃.{1,5}', "非X乃Y"),
    ]

    for phrase in exact_phrases:
        if phrase in content:
            count = content.count(phrase)
            issues.append({
                "type": "ai_template",
                "severity": "P1",
                "problem": f"AI模板句「{phrase}」出现{count}次",
                "phrase": phrase,
                "count": count,
            })

    for pattern, label in combo_patterns:
        matches = re.findall(pattern, content)
        if matches:
            issues.append({
                "type": "ai_template",
                "severity": "P1",
                "problem": f"AI模板句式「{label}」出现{len(matches)}次",
                "phrase": label,
                "count": len(matches),
                "examples": [m[:30] for m in matches[:3]],
            })

    # ================================================================
    # 2. 节奏平坦检测 (P2)
    # ================================================================
    paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
    if len(paragraphs) >= 5:
        para_lengths = []
        for p in paragraphs:
            # 跳过标题行
            clean = re.sub(r'^#+\s*', '', p)
            para_lengths.append(len(clean))

        if para_lengths:
            mid_range = [l for l in para_lengths if 100 <= l <= 150]
            has_short = any(l < 30 for l in para_lengths)
            has_long = any(l > 200 for l in para_lengths)
            mid_ratio = len(mid_range) / len(para_lengths)

            if mid_ratio >= 0.8 and not has_short and not has_long:
                issues.append({
                    "type": "rhythm_flat",
                    "severity": "P2",
                    "problem": f"节奏平坦：{len(mid_range)}/{len(para_lengths)}个段落集中在100-150字，缺少短句和长句变化",
                    "mid_range_count": len(mid_range),
                    "total_paragraphs": len(para_lengths),
                    "mid_ratio": round(mid_ratio, 2),
                })

    # ================================================================
    # 3. 感官锚点密度检测 (P2)
    # ================================================================
    tactile_words = ["烫", "冷", "麻", "痛", "湿", "刺", "沉", "压", "酸", "痒", "涩", "滑", "粗糙", "光滑"]
    auditory_words = ["嗡", "砰", "嗤", "咔", "沙沙", "叮", "哗", "轰", "嘶", "啸"]
    olfactory_words = ["腥", "臭", "香", "焦", "腐", "甜腻", "酸腐"]

    tactile_count = sum(content.count(w) for w in tactile_words)
    auditory_count = sum(content.count(w) for w in auditory_words)
    olfactory_count = sum(content.count(w) for w in olfactory_words)
    total_sensory = tactile_count + auditory_count + olfactory_count

    if total_sensory < 5:
        issues.append({
            "type": "sensory_low",
            "severity": "P2",
            "problem": f"感官描写不足：触觉{tactile_count}次、听觉{auditory_count}次、嗅觉{olfactory_count}次（总计{total_sensory}<5）",
            "tactile": tactile_count,
            "auditory": auditory_count,
            "olfactory": olfactory_count,
            "total": total_sensory,
        })

    # ================================================================
    # 4. 人物区分度检测 (P2)
    # ================================================================
    # 统计引号对话段落
    quote_pattern = re.compile(r'[""''"「」『』]')
    dialogue_paragraphs = []
    for p in paragraphs:
        if quote_pattern.search(p):
            dialogue_paragraphs.append(p)

    if len(dialogue_paragraphs) >= 3:
        # 统计对话段落中是否有伴随动作描写
        # 规则：对话前后20字内是否有非对话的动作描述
        no_action_count = 0
        for dp in dialogue_paragraphs:
            # 去除对话引号内的内容，看剩余部分是否够长（有动作描写）
            stripped = re.sub(r'[""''"「」『』][^""''"「」『』]*[""''"「」『』]', '', dp)
            stripped = stripped.strip()
            # 如果去除对话后剩余文本不足10字，认为没有伴随动作
            if len(stripped) < 10:
                no_action_count += 1

        no_action_ratio = no_action_count / len(dialogue_paragraphs)
        if no_action_ratio > 0.5:
            issues.append({
                "type": "character_blur",
                "severity": "P2",
                "problem": f"人物区分度不足：{no_action_count}/{len(dialogue_paragraphs)}个对话段落无伴随动作描写（{round(no_action_ratio*100)}%）",
                "no_action_count": no_action_count,
                "total_dialogue": len(dialogue_paragraphs),
                "no_action_ratio": round(no_action_ratio, 2),
            })

    # ================================================================
    # 5. 开篇钩子检测 (P1)
    # ================================================================
    opening = content[:300]
    # 检查感官切入（触觉/听觉/嗅觉词）
    all_sensory_opening = tactile_words + auditory_words + olfactory_words
    has_sensory_open = any(w in opening for w in all_sensory_opening)

    # 检查解释性词汇
    explanatory_words = ["是", "位于", "曾经", "传说"]
    explanatory_count = sum(opening.count(w) for w in explanatory_words)

    # 如果前300字是纯背景介绍/上帝视角旁白（解释性词汇>3且无感官切入）
    if explanatory_count > 3 and not has_sensory_open:
        issues.append({
            "type": "opening_hook_weak",
            "severity": "P1",
            "problem": f"开篇钩子不足：前300字为旁白式开篇（解释性词汇{explanatory_count}次，无感官切入）",
            "explanatory_count": explanatory_count,
            "has_sensory_open": has_sensory_open,
        })

    return issues


# ============================================================
# 主检查流程
# ============================================================

def check_file(file_path: str, chapter_num: int = 0) -> dict:
    """对单个文件执行全部检查。"""
    full_path = Path(file_path)
    if not full_path.is_absolute():
        full_path = PROJECT_ROOT / file_path

    if not full_path.exists():
        return {
            "passed": False,
            "file": str(full_path),
            "error": f"文件不存在: {full_path}",
            "issues": [],
            "fixes": [],
        }

    raw = full_path.read_text(encoding="utf-8")

    # 剥掉文件末尾的 ```json 元数据块（章节文件常带 writer 输出的结构化 meta）。
    #
    # 2026-11 修：不剥的话检查器是在读元数据而不是正文——
    # 「方括号 [] 不该出现在正文」全部来自 "level_changes": [] 这类字段，
    # 是彻头彻尾的误报；字数统计也被元数据污染（判「短句堆叠」时不准确）。
    # 正文 = ```json 之前的部分。
    content = raw.split("```json")[0].rstrip() if "```json" in raw else raw
    # 也兼容没有 ``` 围栏、直接以 JSON 结尾的老文件
    if "```json" not in raw:
        trimmed = re.sub(r'\n\{\s*\n?\s*"[a-z_]+"\s*:.*\}\s*$', '', raw, flags=re.DOTALL)
        if trimmed and len(trimmed) > len(raw) * 0.5:
            content = trimmed
    # 规则跟着「文件所属的书」走，而不是跟着活动书走：
    # 检查 书库/乙书/… 的正文时，绝不能拿甲书的境界表/黑名单去套。
    _book = bc.book_from_path(full_path)
    rules = load_rules(_book) if _book else load_rules()
    if _book:
        print(f"📖 规则来源: 《{_book}》")

    all_issues = []
    all_fixes = []

    print(f"🔍 检查文件: {full_path.name}")

    # 1. 性别一致性
    print("  [1/10] 性别一致性检查...")
    gender_issues = check_gender_consistency(content, rules, _book)
    all_issues.extend(gender_issues)
    for issue in gender_issues:
        if issue.get("auto_fix"):
            all_fixes.append(issue["fix"])

    # 2. 世界观黑名单
    print("  [2/10] 世界观黑名单检查...")
    forbidden_issues = check_forbidden_terms(content, rules)
    all_issues.extend(forbidden_issues)

    # 3. 情感总结检测
    print("  [3/10] 旁白式情感总结检测...")
    emotion_issues = check_emotional_summaries(content, rules)
    all_issues.extend(emotion_issues)

    # 4. 世界观合规
    print("  [4/10] 世界观合规检查...")
    worldview_issues = check_worldview_compliance(content, rules)
    all_issues.extend(worldview_issues)

    # 5. 修为追踪
    print("  [5/10] 修为追踪检查...")
    cultivation_issues = check_cultivation_tracking(content, chapter_num, rules)
    all_issues.extend(cultivation_issues)

    # 6. 短句堆叠
    print("  [6/10] 短句堆叠检测...")
    short_issues = check_short_lines(content)
    all_issues.extend(short_issues)

    # 7. 叙事质量
    print("  [7/10] 叙事质量检查...")
    narrative_issues = check_narrative_quality(content, chapter_num)
    all_issues.extend(narrative_issues)

    # 8. 标点规范（2026-11：用户实读发现「AI 乱用符号」）
    print("  [8/10] 标点规范检查...")
    punct_issues = check_punctuation(content, rules)
    all_issues.extend(punct_issues)
    p0_punct = [i for i in punct_issues if i.get("severity") == "P0"]
    if p0_punct:
        # 禁用字符可直接自动修（直角引号→弯引号 等）
        for i in p0_punct:
            if i.get("auto_fix") and i.get("char") and i.get("replacement"):
                all_fixes.append(
                    f"符号「{i['char']}」→「{i['replacement']}」（{i['count']}处）")
        print(f"    ❌ 标点 P0: {len(p0_punct)} 类问题")

    # 8.5 对话占比（2026-11-23 改按弧均值：单章不再卡 20% 下限）
    print("  [9/11] 对话占比检查（弧均值口径）...")
    dlg_issues = check_dialogue_ratio(content, _book, chapter_num)
    all_issues.extend(dlg_issues)
    if dlg_issues:
        print(f"    ⚠️ 对话占比问题 {len(dlg_issues)} 项")

    # 9. 节奏（句长/段落均匀度 + 主语省略；2026-11 新增）
    print("  [9/10] 节奏与主语省略检查...")
    rhythm_issues = check_rhythm(content, rules)
    all_issues.extend(rhythm_issues)
    if rhythm_issues:
        print(f"    ⚠️ 节奏问题 {len(rhythm_issues)} 项")

    # 10. 意象打卡（2026-11：治「每章开头结尾高度相似」）
    print("  [10/10] 意象打卡检查...")
    # 收集前两章的结尾，用于「连续章尾同款」比对
    prev_tails = []
    if chapter_num > 0:
        for back in (1, 2):
            pc = chapter_num - back
            if pc < 1:
                continue
            # 2026-11-26 C37：取稿走统一入口（前两章结尾比对曾因章目录稿找不到而整段跳过）
            for cand in filter(None, [_locate(_book or bc.active_book(), pc)]):
                if cand.exists():
                    pt = cand.read_text(encoding="utf-8")
                    if "```json" in pt:
                        pt = pt.split("```json")[0]
                    prev_tails.append((pc, pt))
                    break
    imagery_issues = check_imagery(content, rules, chapter_num, prev_tails)
    all_issues.extend(imagery_issues)
    if imagery_issues:
        print(f"    ⚠️ 意象打卡 {len(imagery_issues)} 项")

    # 11. AI 连接词密度（rules.md 3.2；此前没有任何代码检查这些词）
    try:
        from style_rules import AI_CONNECTORS, AI_CONNECTORS_PER_KILO
        cn_chars = len(re.findall(r"[\u4e00-\u9fff]", content))
        kilo = max(cn_chars / 1000, 0.1)
        over = []
        for w in AI_CONNECTORS:
            c = content.count(w)
            if c / kilo > AI_CONNECTORS_PER_KILO:
                over.append(f"{w}×{c}({c/kilo:.1f}/千字)")
        if over:
            all_issues.append({
                "type": "ai_connector",
                "severity": "P2",
                "problem": f"AI连接词超密度阈值({AI_CONNECTORS_PER_KILO}/千字): "
                           + "、".join(over),
            })
            print(f"    ⚠️ AI连接词: {'、'.join(over)}")
    except ImportError:
        logger.warning("style_rules.py 缺失，跳过 AI 连接词检查")

    # 叙事质量专项警告
    narrative_p1 = [i for i in narrative_issues if i.get("severity") == "P1"]
    narrative_p2 = [i for i in narrative_issues if i.get("severity") == "P2"]
    narrative_p1_count = len(narrative_p1)
    # 检查P2三个维度是否全部触发
    narrative_p2_types = {i.get("type") for i in narrative_p2}
    rhythm_triggered = "rhythm_flat" in narrative_p2_types
    sensory_triggered = "sensory_low" in narrative_p2_types
    character_triggered = "character_blur" in narrative_p2_types
    all_p2_triggered = rhythm_triggered and sensory_triggered and character_triggered

    if narrative_p1_count > 5:
        print(f"  ⚠️ 叙事质量严重警告：AI模板句出现{narrative_p1_count}次，建议大幅修改")
    if all_p2_triggered:
        print(f"  ⚠️ 叙事质量警告：节奏/感官/人物区分度三项全部触发，建议优化")

    # 判定是否通过
    p0_issues = [i for i in all_issues if i.get("severity") == "P0"]
    passed = len(p0_issues) == 0

    # 2026-11-08 P0-2(B)：意象打卡软阻断。
    # 检测逻辑(check_imagery)早就报 P1/P2，但门禁只认 P0，导致「报了一大堆却拦不下来」
    # —— 这正是用户「8.4分≠满意」的根因。新增软阻断：意象类 P1 ≥3 项，或
    # 单章意象类问题(含 overuse P2) ≥5 项，判不通过并提示重生成。P0 硬阻断不动。
    imagery_p1 = [i for i in all_issues
                  if i.get("severity") == "P1" and i.get("type", "").startswith("imagery_")]
    imagery_all = [i for i in all_issues if i.get("type", "").startswith("imagery_")]
    imagery_soft_block = False
    if len(imagery_p1) >= 3:
        imagery_soft_block = True
        print(f"  ⚠️ 意象打卡软阻断：P1 命中 {len(imagery_p1)} 项（≥3），建议重生成本章")
    elif len(imagery_all) >= 5:
        imagery_soft_block = True
        print(f"  ⚠️ 意象打卡软阻断：单章意象类问题 {len(imagery_all)} 项（≥5），建议重生成本章")
    if imagery_soft_block:
        passed = False

    result = {
        "passed": passed,
        "file": str(full_path),
        "chapter": chapter_num,
        "total_issues": len(all_issues),
        "p0_count": len(p0_issues),
        "p1_count": len([i for i in all_issues if i.get("severity") == "P1"]),
        "p2_count": len([i for i in all_issues if i.get("severity") == "P2"]),
        "issues": all_issues,
        "fixes": all_fixes,
        "checked_at": datetime.now().isoformat(),
    }

    status = "✅ 通过" if passed else "❌ 不通过"
    print(f"  结果: {status} (P0:{len(p0_issues)} P1:{result['p1_count']} P2:{result['p2_count']})")

    return result


def check_all_chapters() -> list[dict]:
    """检查所有章节（活动书的 02_正文 + 定稿归档）。"""
    dirs = [d for d in (bc.chapters_dir(), bc.archive_dir()) if d.is_dir()]
    if not dirs:
        print("❌ 正文目录不存在（先跑 init_new_book.py）")
        return []

    chapter_files = []
    for chapters_dir in dirs:
        chapter_files += [
            f for f in chapters_dir.iterdir()
            if f.suffix == ".md" and f.stem.startswith("第")]
        # 2026-11-26 C37：「章目录」布局（chapters/第NN章/第NN章.md）原来整章漏扫，
        # 而且是静默漏（这一章等于没被检查）。这里把章目录稿一并纳入。
        for _sub in chapters_dir.iterdir():
            if not (_sub.is_dir() and _sub.name.startswith("第")):
                continue
            for _cand in (_sub / f"{_sub.name}.md", _sub / "正文.md"):
                if _cand.is_file():
                    chapter_files.append(_cand)

    results = []
    for fpath in sorted(chapter_files, key=lambda p: p.stem):
        digits = "".join(c for c in fpath.stem if c.isdigit())
        ch_num = int(digits) if digits else 0
        result = check_file(str(fpath), ch_num)
        results.append(result)

    return results


# ============================================================
# 主入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="世界观合规检查工具 — 代码级检查，不依赖LLM",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python world_check.py --file "chapters/第05章.md"
  python world_check.py --chapter 5
  python world_check.py --all
  python world_check.py --all --output report.json
        """,
    )
    parser.add_argument(
        "--file", type=str,
        help="要检查的章节文件路径（相对或绝对路径）"
    )
    parser.add_argument(
        "--chapter", type=int,
        help="按章节号检查（自动定位 chapters/第XX章.md）"
    )
    parser.add_argument(
        "--book", type=str, default=None,
        help="书名（沙盘/多书时显式指定；不传则沿用活动书，保持向后兼容）"
    )
    parser.add_argument(
        "--all", action="store_true",
        help="检查所有章节"
    )
    parser.add_argument(
        "--output", type=str,
        help="将JSON报告输出到文件"
    )
    parser.add_argument(
        "--compact", action="store_true",
        help="紧凑输出（只显示概要）"
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  世界观合规检查工具 (代码级)")
    print("=" * 60)

    if args.all:
        results = check_all_chapters()
        if not results:
            print("❌ 无章节可检查")
            sys.exit(1)

        # 汇总
        total_issues = sum(r["total_issues"] for r in results)
        total_p0 = sum(r["p0_count"] for r in results)
        all_passed = all(r["passed"] for r in results)

        # 2026-11-08 P0-2(B)：单章意象类问题数（P1+P2），用于「意象打卡密度」列
        def _img_density(r):
            return sum(1 for i in r.get("issues", [])
                       if i.get("type", "").startswith("imagery_"))

        print("\n" + "=" * 60)
        print("  检查汇总")
        print("=" * 60)
        print(f"  检查章节数: {len(results)}")
        print(f"  总问题数: {total_issues}")
        print(f"  P0阻塞: {total_p0}")
        print(f"  整体通过: {'✅ 是' if all_passed else '❌ 否'}")

        if not args.compact:
            for r in results:
                status = "✅" if r["passed"] else "❌"
                density = _img_density(r)
                extra = f" | 意象打卡:{density}" if density else ""
                print(f"  {status} 第{r.get('chapter', '?')}章: {r['total_issues']}个问题{extra}")

        output = {
            "passed": all_passed,
            "total_chapters": len(results),
            "total_issues": total_issues,
            "p0_count": total_p0,
            "results": results if not args.compact else [
                {"chapter": r["chapter"], "passed": r["passed"],
                 "total_issues": r["total_issues"],
                 "imagery_density": _img_density(r)}
                for r in results
            ],
        }
    else:
        if args.file:
            file_path = args.file
            # 从文件名推章号（第05章.md / 第05章_最终定稿.md），失败才退回 0
            m = re.search(r"第(\d{1,3})章", Path(args.file).name)
            ch_num = int(m.group(1)) if m else 0
        elif args.chapter:
            # 2026-11 修复：原实现拼 "书库/九曲锈河/02_正文/第NN章.md" 后交给
            # check_file 相对 PROJECT_ROOT(repo根) 解析，而 PROJECT_ROOT 比
            # 其它脚本多爬一层，实际指向 repo 根，路径恒不存在。改为查活动书。
            # 2026-11-25 沙盘修复：显式 --book 时按该书名定位，不再读活动书注册表。
            # 原实现恒用 bc.chapters_dir()（活动书），gate 只传 --chapter 时会去真实书
            # 找沙盘章节 → BROKEN「找不到第1章（我在南梁写死法）」。传 --book 即修。
            book_name = args.book  # None 时沿用活动书，向后兼容
            # 2026-11-26 C37：取稿走统一入口（原来只认 根部/归档 × 新旧后缀，章目录稿看不见）
            found = _locate(book_name or bc.active_book(), args.chapter)
            if found is None:
                print(f"❌ 找不到第{args.chapter}章（{book_name or bc.active_book()}）")
                sys.exit(1)
            file_path = str(found)
            ch_num = args.chapter
        else:
            print("❌ 请指定 --file、--chapter 或 --all")
            sys.exit(1)

        result = check_file(file_path, ch_num)
        output = result

    # 输出 JSON
    if args.output:
        output_path = Path(args.output)
        if not output_path.is_absolute():
            output_path = PROJECT_ROOT / args.output
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n📄 报告已保存: {output_path}")
    else:
        print("\n" + "=" * 60)
        print("  JSON 报告")
        print("=" * 60)
        print(json.dumps(output, ensure_ascii=False, indent=2))

    print("\n✅ 检查完成")


if __name__ == "__main__":
    main()
