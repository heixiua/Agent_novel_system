#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""receipt.py —— 岗位交稿回执（B12 硬门）

背景（2026-11-26 出资人拍板）：
  派单/收单一直靠「人会记得让岗写回执」，等于软绑定。回执一缺，
  accept 照收、approve 照签，交的是谁、按哪张卡交的、有没有装填，事后全查不出。
  本工具把回执做成可机检文件，accept / approve 直接调 check()。

格式（由岗位自己落盘，总控不代写）：
  02_书库/<书>/chapters/第NN章/回执_<role>.md
  必含三样：卡指纹（与 card_md5 一致）、本岗探针行、交的稿 md5。

用法：
  python receipt.py --book 我在南梁写死法 --chapter 2 --role writer          # 校验，rc0/2
  python receipt.py --book 我在南梁写死法 --chapter 2 --role writer --tpl    # 打印骨架
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"
sys.path.insert(0, str(HERE))
from reject import card_md5  # noqa: E402

# 各岗探针行（与 .skill_archive_20261203 里的冻结 SKILL 一字不差；写错=没装填）
PROBES = {
    "writer":  "读约束包｜接收动作不算做功",
    "qc":      "读包｜必改必须指到行",
    "reviser": "读返修包｜只改必改项",
    "control": "读包｜闸门只抓不许",
}


def rpath(book: str, ch: int, role: str) -> Path:
    return BOOKS / book / "chapters" / f"第{ch:02d}章" / f"回执_{role}.md"


def _dispatch_card(book: str, ch: int, role: str) -> str:
    """该岗**派单那一刻**的卡指纹（台账里记的）。

    为什么需要：同一张卡文件常被追加别的岗段落（作家段→质检段），
    文件指纹一变，作家的旧回执就被判「按旧卡交的」——但他交的时候卡是对的。
    所以比对「派单时指纹」或「当前指纹」任一即可，不算放水（真改任务内容会被 accept 的改版告警抓到）。

    2026-11-26 修：原版取该岗「最近一条带 card_md5 的事件」，accept 事件也带 card_md5（且写的是
    当时的卡指纹）→ 收单一次之后，「派单时指纹」被覆盖成当前指纹，回执里按旧卡交的 813E 立刻
    被判不一致，此后 accept 重跑 / approve 全被拒。只认 ev=dispatch。
    """
    p = ENGINE / "05_审核台" / "dispatch_log.jsonl"
    if not p.is_file():
        return ""
    hit = ""
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            ev = json.loads(ln)
        except Exception:
            continue
        if ev.get("ev") != "dispatch":
            continue
        if ev.get("book") == book and int(ev.get("chapter") or 0) == ch \
                and ev.get("role") == role:
            hit = ev.get("card_md5") or ev.get("md5") or hit
    return hit


def _cast_names(book: str, ch: int) -> list[str]:
    p = BOOKS / book / "canon" / f"chapter_cast_第{ch:02d}章.md"
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) >= 2 and cells[1].upper() in ("A", "B", "C"):
            out.append(cells[0])
    return out


def _body_md5(book: str, ch: int) -> str:
    """本章当前稿 md5（工作位优先、归档兜底），与 gate/approve 同口径 12 位。"""
    bd = BOOKS / book / "chapters"
    for p in (bd / f"第{ch:02d}章.md", bd / "定稿归档" / f"第{ch:02d}章.md",
              bd / "定稿归档" / f"第{ch:02d}章_最终定稿.md"):
        if p.is_file():
            return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]
    return ""


def _md5_declared(t: str) -> str:
    """回执/报告自己声明的稿 md5；没写或还是占位符返回空（不拦，只拦写错的）。

    历史上出现过四种写法，都要认：
      稿md5：E351DC3685AA          （短格式）
      稿｜md5 BADF566F79B5｜2435汉字  （质检报告 r2 的写法）
      稿 md5 前 12 位：BADF566F79B5  （作家回执的写法）
      稿：E351DC3685AA              （只写冒号、不带 md5 字样）
    """
    m = re.search(r"稿[^\n]{0,14}?[mM][dD]5[^\n]{0,14}?([0-9A-Fa-f]{8,12})", t)
    if m:
        return m.group(1).upper()
    m = re.search(r"稿\s*[：:｜|]\s*([0-9A-Fa-f]{8,12})", t)
    if m:
        return m.group(1).upper()
    m = re.search(r"[mM][dD]5\s*[：:＝=]\s*([0-9A-Fa-f]{8,12})", t)
    return m.group(1).upper() if m else ""


# 小节标题别名（2026-11-26 B14 二阶）：小节名曾有三套写法——receipt 模板一套、
# 任务卡一套、作家回执按自己习惯又一套（DB-02 写的是「本章末各在场人物状态」）。
# 语义相同却各写各的，机检就按字面判"缺节"。这里集中登记别名，**唯一真源**，
# 判据只认这张表；模板仍输出规范名。
SECTION_ALIASES = {
    "章末状态": ("章末状态", "本章末各在场人物", "章末人物状态", "章末各在场"),
    "新增角色": ("新增角色", "新增人物"),
    "我做了什么": ("我做了什么",),
    "没动什么": ("没动什么",),
}


def _state_section_ok(book: str, ch: int, t: str) -> tuple[bool, str]:
    """作家回执必须有「章末状态」段：否则下一章起点靠猜（C32 闭环最后一环）。

    判据（防糊）：
      · 必须有以 # 开头、含「章末状态」的小节
      · 段内至少覆盖 2 名在场角色（名单取 chapter_cast）
      · 每个被覆盖的角色，名字后 160 字内须出现 知道/不知/处境/瞒/身份 之一
    """
    lines = t.splitlines()
    start = None
    for i, l in enumerate(lines):
        if l.strip().startswith("#") and any(
                k in l for k in SECTION_ALIASES["章末状态"]):
            start = i
            break
    if start is None:
        return False, "回执缺「## 章末状态」小节——下一章没有起点，会把后果当起点写"
    body = "\n".join(lines[start + 1:])
    nxt = [i for i, l in enumerate(lines[start + 1:], start + 1) if l.strip().startswith("#")]
    if nxt:
        body = "\n".join(lines[start + 1:nxt[0]])
    cast = _cast_names(book, ch)
    hits = 0
    bad = []
    for nm in cast:
        pos = body.find(nm)
        if pos < 0:
            continue
        seg = body[pos:pos + 160]
        if any(k in seg for k in ("知道", "不知", "处境", "瞒", "身份")):
            hits += 1
        else:
            bad.append(nm)
    if hits < 2:
        return False, (f"「章末状态」覆盖不足 2 人（现有 {hits} 人；"
                       f"{('有名字没写知道/处境：' + '、'.join(bad)) if bad else '在场名单为空或未写人名'}）")
    return True, f"章末状态 OK（覆盖 {hits} 人）"


def _new_cast_section_ok(t: str) -> tuple[bool, str]:
    """作家回执必须有「新增角色」段（C31 收口）。

    为什么：本章首次出场、不在 characters.json 的人，如果回执不报，
    下一章注入里根本没有他（voice/trigger/行为指纹全空），作家只能自由发挥，
    前后不一致也没人知道。机器无法代填人物卡字段，但可以强制「报」。
    不做的事：不核「报得对不对」，只核「报了」——报「无」也算报。
    """
    lines = t.splitlines()
    start = None
    for i, l in enumerate(lines):
        if l.strip().startswith("#") and any(
                k in l for k in SECTION_ALIASES["新增角色"]):
            start = i
            break
    if start is None:
        return False, "回执缺「## 新增角色」小节——本章新出场的人不报，下一章没有他的约束"
    nxt = [i for i, l in enumerate(lines[start + 1:], start + 1) if l.strip().startswith("#")]
    body = "\n".join(lines[start + 1:(nxt[0] if nxt else len(lines))]).strip()
    if not body:
        return False, "「新增角色」节是空的——要么写人名，要么明确写「无」"
    if body.startswith("<") or ("<填" in body) or ("<人名" in body):
        return False, "「新增角色」节还是模板占位——写人名或写「无」"
    return True, "新增角色已报"


def _card_text(book: str, ch: int) -> str:
    cp = BOOKS / book / "chapters" / f"第{ch:02d}章" / "任务卡.md"
    return cp.read_text(encoding="utf-8", errors="ignore") if cp.is_file() else ""


def _body_lines(book: str, ch: int) -> int:
    sys.path.insert(0, str(HERE / "gates"))
    try:
        import gate  # noqa: E402
        bp = gate.chapter_path(book, ch, "")
        return len(bp.read_text(encoding="utf-8", errors="ignore").splitlines()) if bp.is_file() else 0
    except Exception:
        return 0


def _scene_section_ok(book: str, ch: int, t: str, card: str) -> tuple[bool, str]:
    """「场景落点」机检（C41 落地，2026-11-26）。

    为什么：第1章细纲写 4 场、还明令「不许并」，正文却只剩 2 处地点，
    场二场三全塞进公堂 → 账被说 4 遍、字被拆 5 问，读感是"绕圈不推进"。
    病根不是"章定太死"，是**"不许并"只写在细纲、没有判据**：作家并了场，没人知道。

    判据（卡驱动，卡里没写「场景落点」就不强制，不追溯旧章）：
      · 回执必须有「## 场景落点」小节
      · 每场一行，带章内行号区间（L12–L45 / L12-45 / 12-45 都认）
      · 场数必须 = 卡里声明的「场景数=N」（卡没声明则至少 2 场）
      · 区间必须递增且不重叠（后一场起点 > 前一场终点）
      · 首场起点 ≤ 正文 10%，末场终点 ≥ 正文 90%（漏场/并场/后补尾巴都藏不住）
    只核"落在哪"，不核"写得好不好"——语义仍是质检的事。
    """
    lines = t.splitlines()
    start = None
    for i, l in enumerate(lines):
        if l.strip().startswith("#") and "场景落点" in l:
            start = i
            break
    if start is None:
        return False, "回执缺「## 场景落点」小节——卡要求逐场→正文行号，没有这节就无法判断是否并场"
    nxt = [i for i, l in enumerate(lines[start + 1:], start + 1) if l.strip().startswith("#")]
    body = "\n".join(lines[start + 1:(nxt[0] if nxt else len(lines))])
    rng = re.findall(r"[Ll]?(\d{1,4})\s*[–\-~至]\s*[Ll]?(\d{1,4})", body)
    if not rng:
        return False, "「场景落点」里没有行号区间（写成 `场一（公堂）L12–L45` 这样，每场一行）"
    spans = [(int(a), int(b)) for a, b in rng]
    bad = [(a, b) for a, b in spans if a >= b]
    if bad:
        return False, f"「场景落点」区间起点必须小于终点：{bad}"
    for (a1, b1), (a2, b2) in zip(spans, spans[1:]):
        if a2 <= b1:
            return False, (f"场次区间重叠：L{a1}–L{b1} 与 L{a2}–L{b2}——"
                           f"两场挤在同一段正文，就是细纲说的「并场」")
    want = re.search(r"场景数\s*[=:：]\s*(\d{1,2})", card)
    n = len(spans)
    if want and n != int(want.group(1)):
        return False, (f"场数对不上：卡声明 场景数={want.group(1)}，回执只落 {n} 场"
                       f"（并场是硬伤，不是风格：把两场的账与字挤在一处，堂上只剩一个声音）")
    if n < 2 and not want:
        return False, f"只落了 {n} 场——一章至少 2 场，单场章多半是交代章"
    total = _body_lines(book, ch)
    if total:
        if spans[0][0] > max(10, int(total * 0.1)):
            return False, f"首场从 L{spans[0][0]} 才开始（正文共 {total} 行）——开头那段没落在任何一场"
        if spans[-1][1] < int(total * 0.9):
            return False, f"末场止于 L{spans[-1][1]}（正文共 {total} 行）——最后那段没落在任何一场"
    return True, f"场景落点 OK（{n} 场，递增不重叠）"


def check(book: str, ch: int, role: str, quiet: bool = False) -> tuple[bool, str]:
    """回执三查：在、探针行对、卡指纹与当前任务卡一致。稿 md5 记录在案但不作硬门（历史稿不可追）。
    writer 另加第四查：章末状态段（C32 闭环）。"""
    p = rpath(book, ch, role)
    if not p.is_file() or p.stat().st_size < 50:
        return False, f"缺回执：{p}（须由 {role} 岗自己落盘，总控不代写）"
    t = p.read_text(encoding="utf-8", errors="ignore")
    probe = PROBES.get(role, "")
    if probe and probe not in t:
        return False, f"回执缺本岗探针行「{probe}」——装了没装填，按未装填退回"
    cm = card_md5(book, ch)
    cm_dispatch = _dispatch_card(book, ch, role)
    if (cm or cm_dispatch):
        flat = t.replace(" ", "").replace("\u3000", "")
        _decl_vals = set(re.findall(r"卡指纹[^0-9A-Fa-f]{0,24}([0-9A-Fa-f]{8,12})", flat))
        if (cm and cm in flat) or (cm_dispatch and cm_dispatch in flat):
            pass
        elif not _decl_vals:
            # 回执「卡指纹」这一行缺失或写的不是 8–12 位指纹 —— 这不是「按旧卡交」，是**根本没写**。
            # 报错文案要指到真因，否则总控会去追「旧卡」，方向全错（2026-11-26 实测踩到）。
            return False, (f"回执没写卡指纹（当前卡={cm or '无卡'}／派单时={cm_dispatch or '无'}）："
                           f"补一行「卡指纹：{cm or cm_dispatch or '12位指纹'}」再交")
        else:
            return False, (f"回执卡指纹与任务卡不一致（当前={cm or '无卡'}／派单时={cm_dispatch or '无'}）："
                           f"按旧卡交的，须核后再收")
    # 2026-11-26：回执写了稿 md5 就必须等于现稿——否则「交的是 A、回执写 B」或
    # 「改稿后沿用旧回执」都能混过去。没写不拦（历史回执），写错就拦。
    decl = _md5_declared(t)
    cur = _body_md5(book, ch)
    if decl and cur and not (cur.startswith(decl) or decl.startswith(cur)):
        return False, (f"回执声明稿 md5={decl}，现稿是 {cur}——回执与稿不对应"
                       f"（改稿后须重交回执，不许沿用旧回执）")
    if role == "writer":
        ok, m = _state_section_ok(book, ch, t)
        if not ok:
            return False, m + "｜补这一节再交，不收"
        # C31：第2章起强制报「新增角色」。第1章回执早于本查，不追溯（否则历史单被卡封版）。
        if ch >= 2:
            ok, m = _new_cast_section_ok(t)
            if not ok:
                return False, m + "｜补这一节再交，不收"
        # C41：卡里写了「场景落点」才强制（新卡起生效，不追溯第1/2章）
        card_txt = _card_text(book, ch)
        if "场景落点" in card_txt:
            ok, m = _scene_section_ok(book, ch, t, card_txt)
            if not ok:
                return False, m + "｜并场/漏场须重排场景再交，不收"
    return True, f"回执 OK（卡指纹 {cm or '无卡'}）"


def required_sections(role: str) -> list[str]:
    """回执必需小节（**唯一真源**）。card_gate 第七查读这张表，
    确保任务卡把这几节都写进「交稿两样」——否则作家照卡交、receipt 说缺节、
    收单被拒，两边对不上（2026-11-26 DB-02 就缺「章末状态」被拒）。
    """
    base = ["## 我做了什么", "## 没动什么 / 为什么"]
    if role in ("writer", "reviser"):
        base += ["## 章末状态", "## 新增角色"]
    return base


def template(book: str, ch: int, role: str) -> str:
    cm = card_md5(book, ch) or "<无任务卡>"
    return (f"# 回执 · {role} · {book} 第{ch}章\n\n"
            f"卡指纹：{cm}\n"
            f"稿md5：<填交的稿 md5 前12位>\n"
            f"交稿时间：<YYYY-MM-DD HH:MM>\n\n"
            f"{PROBES.get(role, '')}\n\n"
            f"## 我做了什么\n- <逐条：按卡哪一条→改/写了什么→在哪一行>\n\n"
            f"## 没动什么 / 为什么\n- <声明锁死项：字数不降、文白比、视角、声纹、伏笔钩子未碰>\n\n"
            f"## 章末状态（必填：下一章的起点，缺这段收单直接拒）\n"
            f"- <在场角色>：身份／处境／知道什么／瞒着什么（至少覆盖 2 名在场角色，照 chapter_cast 名单）\n\n"
            f"## 新增角色（必填：本章首次出场、不在册的人物；没有就写「无」）\n"
            f"- <人名>：什么身份／在第几行首次出现／带了什么信息（确实没有就写：无）\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="岗位交稿回执校验（B12）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--role", required=True, choices=list(PROBES))
    ap.add_argument("--tpl", action="store_true", help="打印回执骨架，不校验")
    a = ap.parse_args()
    if a.tpl:
        print(template(a.book, a.chapter, a.role))
        return 0
    ok, msg = check(a.book, a.chapter, a.role)
    print(("[OK] " if ok else "[拒绝] ") + msg)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
