#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/scheduler.py —— 24h 流水线状态机（人审闸在封版前）。

核心纪律（用户2026-11-22决定）：
  - 自动：细纲已就位的章 → 作家写 → gate → 质检
  - 停等人审：质检通过 ≠ 封版。必须用户阅读+确认，才生成 approved 标记
  - 反馈驱动改稿：用户不满意 → feedback 文件 → 作家读它改 → 再 gate → 再人审
  - 崩溃恢复：每步状态写 04_状态/pipeline.json，重启从最近状态续，不重复劳动

状态机（每章）：
  TODO → DRAFTING → GATED → QC → AWAIT_HUMAN → (APPROVED→SEALED) / (REVISION→DRAFTING)
  侧支（2026-11-25）：磁盘上已归档但无有效批文 → ARCHIVED_UNSIGNED（不是封版，是待签）。

  2026-11-25 出资人令：draft / qc 两步不由引擎跑（不用 API 写正文），
  它们是人工断点，引擎只跑 gate / positive / seal。见下方 MANUAL_STEPS。

用法：
  python scheduler.py --book 我在南梁写死法 --status       # 看各章状态
  python scheduler.py --book 我在南梁写死法 --step 9       # 推进第9章一步（不循环）
  python scheduler.py --book 我在南梁写死法 --loop         # 24h循环（--once-run 单轮测试）
  python scheduler.py --book 我在南梁写死法 --reset-state  # 重置状态（慎用）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"
STATE_DIR = ENGINE / "04_状态"
STATE_FILE = STATE_DIR / "pipeline.json"
FEEDBACK = ENGINE / "05_审核台" / "feedback"
CONFIG = ENGINE / "03_配置" / "books.json"

# 状态定义
ST = ["TODO", "DRAFTING", "GATED", "QC", "AWAIT_HUMAN", "REVISION", "APPROVED", "SEALED",
      # 2026-11-25 新增：磁盘上已归档、但**没有有效人审批文**。归档只是位置，不是批准。
      # 与 SEALED 严格区分，避免"文件在 定稿归档 = 已封版"的假账（seal.py 同口径已修）。
      "ARCHIVED_UNSIGNED"]
HUMAN_GATE = "AWAIT_HUMAN"  # 封版前必须过的闸


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    # 原子写：先写同目录临时文件再 os.replace，避免写一半被读/被杀留下半个 JSON。
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------------------
# pipeline.json 写锁（2026-11-24 出资人裁定：修 12:33 同写事故根因）
# 任何「读-改-写」pipeline 的整段临界区都必须包在 state_lock() 里。
# Windows 用 msvcrt.locking 独占锁住一个 .lock 哨兵文件；其它平台用
# O_CREAT|O_EXCL 轮询建锁文件（带超时，超时即报错退出，绝不跳过锁写状态）。
# ---------------------------------------------------------------------------
LOCK_FILE = STATE_DIR / "pipeline.json.lock"


@contextmanager
def state_lock(timeout: float = 30.0):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    if os.name == "nt":
        try:
            import msvcrt
        except ImportError:
            msvcrt = None
        if msvcrt is not None:
            fh = open(LOCK_FILE, "a+b")
            got = False
            while time.time() < deadline:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    got = True
                    break
                except OSError:
                    time.sleep(0.05)
            if not got:
                fh.close()
                raise RuntimeError("获取 pipeline.json 写锁超时（另一进程正在写）")
            try:
                yield
            finally:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                finally:
                    fh.close()
            return
    # 非 Windows：独占创建锁文件
    while True:
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            if time.time() >= deadline:
                raise RuntimeError("获取 pipeline.json 写锁超时（另一进程正在写）")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            LOCK_FILE.unlink()
        except FileNotFoundError:
            pass


def mutate_state(fn):
    """在锁内读-改-写 pipeline；fn(state_dict) 原地修改，返回其返回值。"""
    with state_lock():
        s = get_state()
        ret = fn(s)
        save_json(STATE_FILE, s)
        return ret


def is_dry(out: dict) -> bool:
    """派单返回是否处于干跑（NOVEL_DRY=1）。干跑只拼 messages，不落任何状态/文件。"""
    return bool(out.get("dry"))


def dry_notice(role: str, out: dict) -> None:
    print(f"[dry] {role} 干跑：只拼 messages {out.get('messages_chars', 0)} 字，不写状态/正文/卡")


def state_key(book: str, ch: int) -> str:
    return f"{book}::第{ch}章"


def get_state() -> dict:
    return load_json(STATE_FILE, {"chapters": {}, "note": "pipeline状态真源"})


def set_ch_state(book: str, ch: int, status: str, detail: str = "") -> None:
    # 干跑全局护栏（2026-11-24）：NOVEL_DRY=1 只拼 messages，绝不写状态真源。
    # 放在最底层，覆盖所有调用方（step 的反馈转态、失败回退等），不靠各岗自觉。
    import os as _os  # noqa: PLC0415
    if _os.environ.get("NOVEL_DRY") == "1":
        print(f"[dry] 跳过状态写入 {book}::第{ch}章 → {status}")
        return
    # 防测试/拼错书名污染真状态文件：只接受 books.json 注册过的书
    try:
        _cfg = json.loads((ENGINE / "03_配置" / "books.json").read_text(encoding="utf-8"))
        if book not in _cfg.get("books", {}):
            print(f"[guard] 拒绝写状态：books.json 未注册书「{book}」")
            return
    except Exception:
        pass
    def _apply(s):
        k = state_key(book, ch)
        cur = s["chapters"].get(k, {})
        cur.update({"status": status, "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "detail": detail})
        s["chapters"][k] = cur
    mutate_state(_apply)


# ---- Step 级检查点（2026-11-22 补，对标 ainovel-cli）----
# 章节级状态只说"在写"，Step级精确到 plan/draft/gate/positive/qc/seal 每一步，
# 每步记 md5+时间。崩溃后 --status 能看到卡在哪一步，--resume 从那步续，不重复劳动。
STEPS = ("plan", "draft", "gate", "positive", "qc", "seal")
# 2026-11-25 出资人令："不用 API 调用写正文，已经实测 API 写出来的不行"。
# 因此 draft（写正文）与 qc（判稿）不由引擎执行，它们是**人工断点**：
#   正文 = 会话产出 → 人落盘；判稿 = 质检会话出报告 → 人落盘；
#   引擎只负责 gate（机器验）/ positive（正样本)/ seal（封版）。
# 这两个 step 只用于记"人已交付"的时间点与 md5，禁止当成"引擎跑过"。
MANUAL_STEPS = ("draft", "qc")


def chapter_md5_of(book: str, ch: int) -> str:
    """本章正文 md5（12 位大写）。**取稿走 gate 的取稿表，不自己再写一份**。

    2026-11-26 C37/A6 对账：这里原有一套独立顺序（根部 → 归档，每处试两种后缀），
    gate 却是「根部 → 章目录 → 归档」。同一章状态机读 A 文件、闸门读 B 文件，
    md5 对不上就会判「同一份稿却没跑过 gate」。统一到 chapter_candidates，
    哪个文件排第一就以哪个为准，两边永远同源。
    """
    import hashlib  # noqa: E402

    hit = None
    try:
        from chapter_locator import locate_any as _la   # 不看体积，空稿也要算
        hit = _la(BOOKS / book, int(ch))
    except Exception:  # noqa: BLE001
        hit = None
    if hit is None:                                     # 兜底：老路径（书2 旧稿）
        bd = BOOKS / book
        for sub in ("chapters", "chapters/定稿归档"):
            for suffix in ("", "_最终定稿"):
                p = bd / sub / f"第{ch:02d}章{suffix}.md"
                if p.is_file():
                    hit = p
                    break
            if hit:
                break
    return hashlib.md5(hit.read_bytes()).hexdigest().upper()[:12] if hit else ""


def set_step(book: str, ch: int, step: str, result: str = "done", note: str = "") -> None:
    """记一步检查点。result: done/fail/skip。带正文 md5，快照可追溯。"""
    if step not in STEPS:
        return
    import os as _os  # noqa: PLC0415
    if _os.environ.get("NOVEL_DRY") == "1":
        print(f"[dry] 跳过步骤写入 {book}::第{ch}章 step={step}")
        return
    def _apply(s):
        k = state_key(book, ch)
        cur = s["chapters"].setdefault(k, {})
        steps = cur.setdefault("steps", {})
        steps[step] = {"result": result, "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                       "md5": chapter_md5_of(book, ch), "note": note[:120]}
    mutate_state(_apply)


def show_steps(book: str, ch: int) -> None:
    s = get_state()
    cur = s["chapters"].get(state_key(book, ch), {})
    steps = cur.get("steps", {})
    print(f"=== {book} 第{ch}章 Step检查点 ===")
    print(f"  状态: {cur.get('status','?')}  正文md5: {chapter_md5_of(book,ch)}")
    for st in STEPS:
        v = steps.get(st)
        tag = "（会话产出·引擎不跑）" if st in MANUAL_STEPS else ""
        print(f"  {st:9s} {v['result'] if v else '—':5s} {v['at'] if v else '':20s} {v.get('md5','') if v else ''} {v.get('note','')[:40] if v else ''}{tag}")


def has_feedback(book: str, ch: int) -> bool:
    """用户有没有写新反馈（未处理的）。"""
    pat = f"feedback_{book}_第{ch:02d}章_*.md"
    return len(list(FEEDBACK.glob(pat))) > 0


# 返修失败计数上限（2026-11-24 出资人裁定）：同章连返 ≥3 次停手，不再烧模型。
# 计数放反馈文件旁的 .attempts 旁车文件；成功消费反馈时一并清掉。
REVISION_MAX_ATTEMPTS = 3


def _attempt_path(fb: Path) -> Path:
    return fb.with_suffix(fb.suffix + ".attempts")


def get_attempts(fb: Path) -> int:
    p = _attempt_path(fb)
    try:
        return int(p.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def bump_attempt(fb: Path) -> int:
    n = get_attempts(fb) + 1
    _attempt_path(fb).write_text(str(n), encoding="utf-8")
    return n


def clear_attempt(fb: Path) -> None:
    _attempt_path(fb).unlink(missing_ok=True)


def has_approval(book: str, ch: int) -> bool:
    """用户有没有确认封版——**必须验真**（2026-11-24 修，审核 R-05）。

    原来只判"存在一个 approved_*.json"：手放一份旧批文就能从 HUMAN_GATE 推到 APPROVED。
    现在与 seal 用同一套判据：文件名含 book+章号，且 confirmed is True，且 md5 前 8 位
    与当前正文一致。任何一条不符都当作没批。
    """
    cur = chapter_md5_of(book, ch)
    for f in FEEDBACK.glob(f"approved_{book}_第{ch:02d}章_*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("confirmed") is not True:
            print(f"  [approval] ✗ {f.name}：confirmed 不是 true，不算批")
            continue
        ev = str(d.get("md5") or "")[:8].upper()
        if cur and ev and ev != cur[:8].upper():
            print(f"  [approval] ✗ {f.name}：批文 md5 {ev} 与当前正文 {cur[:8]} 不符")
            continue
        return True
    return False


def show_status(book: str) -> None:
    s = get_state()
    keys = [k for k in s["chapters"] if k.startswith(book + "::")]
    print(f"=== {book} pipeline 状态 ===")
    if not keys:
        print("  （还没有推进记录。用 --step N 开始）")
    for k in sorted(keys):
        v = s["chapters"][k]
        print(f"  {k.split('::')[1]:8s} {v.get('status','?'):12s} {v.get('at','')} {v.get('detail','')[:50]}")


def sync_from_disk(book: str) -> int:
    """2026-11-24 修（审核 B-15 / C-02）：把 定稿归档/ 的实际文件回填进 pipeline。

    背景：书1 8 章正文都在 定稿归档/，pipeline.json 却 0 条记录（第8章那条还是测试补的），
    状态机与磁盘两套账；seal.py 又以「文件在归档就算已封」放行 → 状态永远不知情。
    只补「磁盘有、记录无」的章；已有记录一律不动（不覆盖人工判定的状态）。
    """
    import re as _re
    bd = BOOKS / book / "chapters" / "定稿归档"
    if not bd.is_dir():
        print(f"[sync] {book} 没有 定稿归档/ 目录")
        return 0
    seen, added, skipped = [], [], []
    def _apply(s):
        for f in sorted(bd.glob("第*.md")):
            m = _re.match(r"第(\d+)章", f.name)
            if not m:
                continue
            ch = int(m.group(1))
            seen.append(ch)
            k = state_key(book, ch)
            cur = s["chapters"].get(k)
            if cur and cur.get("status"):
                skipped.append(f"第{ch}章(已有 {cur.get('status')})")
                continue
            md5 = chapter_md5_of(book, ch)
            # 2026-11-25 修：归档里有没有有效批文，决定它是"真封版"还是"归档未签"。
            # 原来一律写 SEALED_UNVERIFIED（且该值不在 ST 白名单），SEALED 前缀还让
            # audit_sealed 把它当已封体检。现在：有批文→SEALED；无批文→ARCHIVED_UNSIGNED。
            signed = has_approval(book, ch)
            s["chapters"][k] = {
                "status": "SEALED" if signed else "ARCHIVED_UNSIGNED",
                "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "detail": (f"由 定稿归档/{f.name} 回填（md5 {md5}），有有效人审批文"
                           if signed else
                           f"由 定稿归档/{f.name} 回填（md5 {md5}），**无有效人审批文=归档未签，不算封版**"),
            }
            added.append(f"第{ch}章")
    mutate_state(_apply)
    print(f"[sync] {book}：磁盘 {len(seen)} 章 / 新增 {len(added)} 条 / 跳过 {len(skipped)} 条")
    if added:
        print("  新增：" + "、".join(added))
    if skipped:
        print("  保留：" + "、".join(skipped))
    return 0


def checkout_chapter(book: str, ch: int) -> int:
    """把归档稿检出到工作位（chapters/第NN章.md），供返修岗改。

    2026-11-24（出资人定"P1 全部返修"后补）：返修岗读的是
    chapters/第NN章.md，而书1 正文只在 定稿归档/（12:33 又把平铺稿清走了），
    直接 --step 会"没有现稿可改"→ 整章盲写。返修前必须先检出。
    """
    arc = BOOKS / book / "chapters" / "定稿归档" / f"第{ch:02d}章.md"
    tgt = BOOKS / book / "chapters" / f"第{ch:02d}章.md"
    if not arc.is_file():
        print(f"✗ 归档里没有第{ch}章")
        return 2
    if tgt.is_file():
        print(f"[checkout] 工作位已有稿（md5 {chapter_md5_of(book, ch)}），不覆盖。要强制请先手动移走")
        return 0
    # 2026-11-25：检出＝要把归档这一版改掉，先把归档这份原样留进 _旧稿_返修前/（带 md5）。
    # 否则返修改完后，归档里那版与新稿 md5 不符，谁也说不清"被改之前长什么样"；
    # 而 定稿归档 又被 40 多处代码当"归档兜底"读，混装旧稿就会让检查器对着废稿下结论。
    old_dir = BOOKS / book / "chapters" / "_旧稿_返修前"
    old_dir.mkdir(parents=True, exist_ok=True)
    am = chapter_md5_of(book, ch)
    bak = old_dir / f"第{ch:02d}章_{am[:8]}.md"
    if not bak.exists():
        shutil.copy2(arc, bak)
        print(f"[checkout] 备份归档原稿 → _旧稿_返修前/{bak.name}")
    shutil.copy2(arc, tgt)
    tgt.chmod(0o644)
    # 2026-11-25（闭环补口）：检出即视为"这版离开定稿区"。归档只该留"带有效批文且当前生效"的稿；
    # 留着一份旧版，全库十几个只读 定稿归档 的检查器就会对着旧稿下结论（P1/P2 都不可信）。
    # 所以检出后归档这份直接移出——正文只在工作位，旧版只在 _旧稿_返修前/，两边都有据可查。
    try:
        arc.chmod(0o644)
        arc.unlink()
        print(f"[checkout] 归档旧版已移出定稿区（备份在 _旧稿_返修前/{bak.name}）")
    except OSError as e:
        print(f"[checkout] ⚠ 归档旧版移出失败（{e}）——已封副本仍在，下次闸门会读它，请人工清")
    print(f"[checkout] 第{ch}章 → chapters/{tgt.name}（{len(tgt.read_text(encoding='utf-8'))} 字，返修岗从这里改）")
    return 0


def replace_chapter(book: str, ch: int, src: str) -> int:
    """替换已归档章正文——**唯一合规写入口**（R-03 阻止层，2026-11-24）。

    定稿归档里的文件已设只读，任何脚本/人直接写会被系统拒（Permission denied）。
    要改已封章只有这条路：旧稿先备份到 98_归档/覆盖前/，再落新稿，
    台账**故意不更新**，于是 `--audit-sealed` 会立刻报「已封副本被改」——
    逼着改完必须重跑闸门、重新封版，不许悄悄改完就算完。
    """
    import os as _os
    arc = BOOKS / book / "chapters" / "定稿归档" / f"第{ch:02d}章.md"
    new = Path(src)
    if not new.is_file():
        print(f"✗ 新稿不存在: {src}")
        return 2
    if not arc.is_file():
        print(f"✗ 归档里没有第{ch}章，无需替换（新章走 --step 正常流程）")
        return 2
    bak_dir = ENGINE / "98_归档" / "覆盖前"
    bak_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = bak_dir / f"第{ch:02d}章_替换前_{ts}.md"
    old_md5 = chapter_md5_of(book, ch)
    shutil.copy2(arc, bak)

    _chmod(arc, readonly=False)
    try:
        shutil.copy2(new, arc)
    finally:
        _chmod(arc, readonly=True)
    new_md5 = chapter_md5_of(book, ch)
    print(f"[replace] 第{ch}章 {old_md5} → {new_md5}")
    print(f"[replace] 旧稿备份 → {bak}")
    print(f"[replace] 台账未更新 → 体检会报「已封副本被改」，请重跑闸门再重新封版")
    return 0


def _chmod(p: Path, readonly: bool) -> None:
    """Windows 上 chmod 只认只读位：S_IREAD 置只读、S_IWRITE 解开（0o644 无效）。"""
    import os as _os
    import stat as _stat
    try:
        _os.chmod(p, _stat.S_IREAD if readonly else _stat.S_IWRITE)
    except Exception as e:
        print(f"  [chmod] 失败 {p.name}: {e}")


def audit_all() -> int:
    """全库 md5 日检（2026-11-24）：对照 98_归档/封版md5台账.json 的 12 条，
    逐条比对 定稿归档/ 里现文件的 md5。只读扫描，不改台账、不改状态、不碰封版契约。
    输出三态：一致 / 篡改（md5 不符）/ 缺文件。篡改或缺失 → exit=1。
    """
    import hashlib as _hl  # noqa: PLC0415
    ledger_path = ENGINE / "98_归档" / "封版md5台账.json"
    led = load_json(ledger_path, {})
    rows = []
    for key, rec in led.items():
        if key.startswith("_"):
            continue
        book, _, _chap = key.partition("::")
        fn = rec.get("file") if isinstance(rec, dict) else None
        want = (rec.get("md5") or "").upper() if isinstance(rec, dict) else ""
        d = BOOKS / book / "chapters"
        p = d / "定稿归档" / fn if fn else None
        where = "归档"
        if not p or not p.is_file():
            # 与 gate.py L133-149 一致：工作位优先、归档兜底；这里反过来先查归档，
            # 归档没有就查工作位（书2 第1/4章就在工作位、md5 与台账一致）。
            p2 = d / fn if fn else None
            if p2 and p2.is_file():
                p, where = p2, "工作位"
        if not p or not p.is_file():
            rows.append((key, "缺文件", want, "", "—"))
            continue
        got = _hl.md5(p.read_bytes()).hexdigest().upper()
        rows.append((key, "一致" if got == want else "篡改", want, got[:12], where))
    print("=== 全库 md5 日检（封版md5台账 12 条）===")
    bad = 0
    for key, state, want, got, where in rows:
        if state == "一致":
            print(f"  ✓ {key:28s} {got}（{where}）")
        else:
            bad += 1
            print(f"  ✗ {key:28s} {state}（台账 {want[:12]} / 现 {got or '无文件'}）")
    print(f"\n合计 {len(rows)} 条：一致 {len(rows)-bad} / 篡改或缺 {bad}")
    # 资产盘点接入（2026-11-24）：每轮 --audit-all 顺带出一份盘点，写入运行日志目录。
    # 让「多少工具/多少孤儿/多少临时文件」由机器回答，不靠人记。
    try:
        sys.path.insert(0, str(HERE))
        from paths import log_dir  # noqa: E402
        import asset_inventory as ai  # noqa: E402
        rep = ai.build_report()
        ai_f = log_dir()
        ai_f.mkdir(parents=True, exist_ok=True)
        out = ai_f / f"asset_inventory_{datetime.now().strftime('%Y%m%d')}.md"
        out.write_text("# 资产盘点（scheduler --audit-all 每轮产出）\n\n```\n"
                       + ai.fmt(rep) + "\n```\n", encoding="utf-8")
        print(f"\n[asset_inventory] py={rep['py_total']} 闸门检查器="
              f"{len(rep['classes']['gate_checker'])} 孤儿={len(rep['orphans'])} "
              f"未接链CLI={len(rep['cli_unchained'])} → {out.name}")
    except Exception as e:
        print(f"[asset_inventory] 跳过（{e}）")
    return 1 if bad else 0


def audit_sealed(book: str) -> int:
    """列出「状态说已封、但今天闸门不给过」的章（R-02 的验收命令）。

    只要一章挂着 SEALED（含 SEALED_UNVERIFIED），就该问：它过得了今天的 seal 吗？
    这里用最新证据的 P1 直接回答；没有证据的单独列出来。
    """
    s = get_state()
    led = load_json(ENGINE / "98_归档" / "封版md5台账.json", {})
    rows = []
    for k, v in s["chapters"].items():
        if not k.startswith(book + "::"):
            continue
        st = str(v.get("status") or "")
        # 2026-11-25：归档未签（ARCHIVED_UNSIGNED）也要体检——它既不是封版、也不在返修，
        # 最容易长期挂着无人管。原来只 startswith("SEALED") 会把它漏得干干净净。
        if not (st.startswith("SEALED") or st == "ARCHIVED_UNSIGNED"):
            continue
        ch = int(k.split("::")[1].replace("第", "").replace("章", ""))
        p1 = latest_gate_p1(book, ch)
        # R-03 检测层：定稿归档里的副本有没有被绕过 seal 改过
        rec = led.get(f"{book}::第{ch}章") or {}
        cur = chapter_md5_of(book, ch)
        tampered = bool(rec.get("md5")) and bool(cur) and rec["md5"][:12] != cur[:12]
        rows.append((ch, st, p1, rec.get("md5", "")[:12], cur[:12], tampered))
    bad = [r for r in rows if r[2] > 0]
    noev = [r for r in rows if r[2] == 99]
    tamp = [r for r in rows if r[5]]
    unsigned = [r for r in rows if r[1] == "ARCHIVED_UNSIGNED"]
    print(f"=== {book} 封版体检 ===")
    for ch, st, p1, led_md5, cur_md5, tampered in sorted(rows):
        flag = "✗ 过不了" if p1 > 0 else ("? 无证据" if p1 == 99 else "✓")
        if st == "ARCHIVED_UNSIGNED":
            flag = "? 归档未签（无有效批文）"
        extra = f"  ⚠ 已封副本被改（台账{led_md5} → 现{cur_md5}）" if tampered else ""
        print(f"  第{ch}章  {st:18s} 最新P1={p1:<3}  {flag}{extra}")
    print(f"\n合计 {len(rows)} 条记录：过不了 {len(bad)} 条、无证据 {len(noev)} 条、"
          f"已封副本被改 {len(tamp)} 条、归档未签 {len(unsigned)} 条")
    return 1 if (bad or noev or tamp or unsigned) else 0


def run_inject_audit(book: str, ch: int) -> int:
    """链上自检：本章写作所需的注入文件齐不齐（2026-11-24 接链）。

    原来 inject_audit.py 靠人记得手动跑，漏了没人知道；接在「闸门过、进质检前」
    这一步，让"文件真源"这件事每章自动核一次。只告警，不改变状态——
    缺料是内容侧欠账，不该拦住已经过闸门的章节，但必须留痕。
    """
    p = Path(__file__).resolve().parent / "inject_audit.py"
    if not p.is_file():
        return 0
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(p), "--book", book],
                           capture_output=True, text=True, encoding="utf-8", timeout=90)
    except Exception as e:
        print(f"[inject] 跳过自检（{e}）")
        return 0
    keep = [l for l in (r.stdout or "").splitlines()
            if ("缺 " in l or "✓" in l or "薄" in l or "总" in l)]
    for l in keep[-5:]:
        print(f"[inject] {l.strip()}")
    return 0


def step(book: str, ch: int) -> int:
    """推进一章一步。每次调用只做一步，做完写状态，可安全中断。"""
    cfg = load_json(CONFIG, {})
    if book not in cfg.get("books", {}):
        print(f"✗ 未配置的书: {book}")
        return 2
    # 2026-11-24 审核第四轮 R-16：冻结章仍可被 --step 派返修（第1章撞过冻结令）。
    # 冻结是出资人意志，代码必须硬拦，不能只靠闸门那句提示。
    frozen = {int(x) for x in (cfg["books"][book].get("frozen_chapters") or [])}
    if ch in frozen:
        print(f"[step] {book}::第{ch}章 已冻结 → 拒绝派卡。"
              f"要动它先改 03_配置/books.json 的 frozen_chapters")
        return 0
    s = get_state()
    k = state_key(book, ch)
    cur = s["chapters"].get(k, {"status": "TODO"})
    status = cur.get("status", "TODO")

    # 用户反馈优先：任何状态（除SEALED）发现新反馈 → 转 REVISION
    if status != "SEALED" and has_feedback(book, ch):
        print(f"[step] {k} 发现用户反馈 → REVISION")
        set_ch_state(book, ch, "REVISION", "用户写了修改意见，作家需按反馈改")
        return dispatch_revision(book, ch)

    if status == "TODO":
        # 2026-11-24 修（审核 B-05）：有正文就不派作家。key 打通后 --step 会真调模型
        # 真覆盖，书2 第4章那份唯一过字数关的稿会被冲掉，且覆盖前不备份。
        # 12:33 事故补丁（R-07）：守卫原来只看 chapters/第NN章.md，漏了
        # chapters/定稿归档/第NN章.md —— 书1 八章正文全在归档里，于是被判"没稿"、
        # 真派了作家重写八章（模型真调用）。现在两处都认，归档优先。
        tgt = BOOKS / book / "chapters" / f"第{ch:02d}章.md"
        arc = BOOKS / book / "chapters" / "定稿归档" / f"第{ch:02d}章.md"
        src = arc if (arc.is_file() and arc.stat().st_size > 500) else tgt
        if src.is_file() and src.stat().st_size > 500:
            md5 = chapter_md5_of(book, ch)
            print(f"[step] {k} 正文已存在（{src.parent.name}/{src.name} md5 {md5}）→ 不重写，跑闸门")
            # 2026-11-24 修（审核 R-01）：原来先写 GATED 再跑 gate，gate 返回 1 也不回写，
            # 中途看 --status 会以为已过闸门。现在按闸门结果定状态。
            rc = run_gate(book, ch)
            p1 = latest_gate_p1(book, ch)
            if rc != 0 or p1 > 0:
                set_ch_state(book, ch, "REVISION", f"闸门未过 P1={p1}，正文 md5 {md5}")
                print(f"[step] {k} 闸门未过（P1={p1}）→ REVISION")
            else:
                set_ch_state(book, ch, "GATED", f"闸门通过 P1=0，正文 md5 {md5}")
            return rc
        print(f"[step] {k} TODO → DRAFTING（派作家写）")
        set_ch_state(book, ch, "DRAFTING", "已派作家，等待正文落盘")
        return dispatch_writer(book, ch)

    if status == "DRAFTING":
        # 检查正文是否落盘
        book_dir = BOOKS / book
        found = any((book_dir / "chapters" / f"第{ch:02d}章{s}.md").is_file()
                    for s in ("", "_最终定稿"))
        if not found:
            print(f"[step] {k} 正文未落盘，作家还在写（本步不动）")
            return 0
        print(f"[step] {k} 正文已落盘 → 跑 gate")
        # 2026-11-24 修（审核 R-01）：同样按闸门结果回写，不再无条件写 GATED
        rc = run_gate(book, ch)
        p1 = latest_gate_p1(book, ch)
        if rc != 0 or p1 > 0:
            set_ch_state(book, ch, "REVISION", f"闸门未过 P1={p1}（正文刚落盘）")
            print(f"[step] {k} 闸门未过（P1={p1}）→ REVISION")
        else:
            set_ch_state(book, ch, "GATED", "正文落盘，闸门通过 P1=0")
        return rc

    if status == "GATED":
        # 2026-11-24 修（审核 B-04）：原代码丢弃 run_gate 返回码，不查 P1 直接进 QC
        # → 闸门形同摆设。P1 不为 0 一律退回，不许进质检。
        p1 = latest_gate_p1(book, ch)
        if p1 == 99:
            print(f"[step] {k} GATED 但无闸门证据 → 先跑 gate")
            return run_gate(book, ch)
        if p1 > 0:
            print(f"[step] {k} GATED 但闸门 P1={p1} → REVISION（P1 不为 0 不许进质检）")
            set_ch_state(book, ch, "REVISION", f"闸门P1={p1}，需返修")
            return 0
        # 链上自检：注入完整性（原来靠人手动跑 inject_audit）
        run_inject_audit(book, ch)
        # 正向兑现检查：爽点/钩子/节奏有没有写到位（负向 gate 之后、语义质检之前）
        print(f"[step] {k} 闸门 P1=0，跑正向兑现检查（爽点/钩子/节奏）…")
        pos = run_positive_check(book, ch)
        if pos == 1:
            print(f"[step] {k} 正向检查 P1 未过 → REVISION（带定向指令重写）")
            set_ch_state(book, ch, "REVISION", "正向检查P1：爽点/钩子/节奏未兑现")
            return 0  # 下一轮 step 会按 REVISION 处理；具体反馈由人审补充
        print(f"[step] {k} 正向检查过 → QC（语义质检）")
        set_ch_state(book, ch, "QC", "转质检（语义层，正向检查已过）")
        return dispatch_qc(book, ch)

    if status == "QC":
        print(f"[step] {k} 质检通过 → AWAIT_HUMAN（**停，等人审**）")
        set_ch_state(book, ch, HUMAN_GATE, "质检通过，等用户在审核台阅读")
        return 0

    if status == HUMAN_GATE:
        if has_approval(book, ch):
            print(f"[step] {k} 用户已确认 → APPROVED，下一步 seal 封版")
            set_ch_state(book, ch, "APPROVED", "人审通过，可封版")
            return 0
        print(f"[step] {k} 仍等人审（封版前硬闸，机器不自动过）")
        return 0

    if status == "REVISION":
        return dispatch_revision(book, ch)

    if status == "APPROVED":
        # 2026-11-24 修（审核 B-02）：原代码只改 JSON 状态就打印「调 seal.py」，从不真调
        # → 文件永远不进 定稿归档，一章到不了真 SEALED。现在真跑 seal，失败就退回 APPROVED。
        print(f"[step] {k} APPROVED → SEALED（调 seal.py）")
        import subprocess  # noqa: PLC0415
        rc = subprocess.run(
            [sys.executable, "-X", "utf8", str(HERE / "gates" / "seal.py"),
             "--book", book, "--chapter", str(ch)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        tail = (rc.stdout or "").strip().splitlines()[-4:]
        for ln in tail:
            print("  " + ln)
        if rc.returncode != 0:
            print(f"[step] {k} ✗ seal 拒绝（exit={rc.returncode}）→ 留在 APPROVED，别自行判封")
            set_ch_state(book, ch, "APPROVED", f"seal 拒绝 exit={rc.returncode}，需人处理")
            return rc.returncode
        set_ch_state(book, ch, "SEALED", "seal.py 通过，文件已入库定稿归档")
        return 0

    print(f"[step] {k} 状态 {status} 无需动作")
    return 0


def plan_card(book: str, ch: int, force: bool = False) -> int:
    """任务卡只认文件，不再自动造卡（2026-11-25 改）。

    契约第 9 条：任务卡由总控写、由出资人整段贴给作家；总控写卡不许给台词、不许写"你觉得"。
    旧版这里是 agent 岗位自动生成卡（爽点/钩子规格交给模型定）——那是 API 时代的遗留，
    会话级 Agent 下属于越权：规格必须人来定。现在本函数只回答"卡在不在"。
    """
    book_dir = BOOKS / book
    card_path = book_dir / "chapters" / f"第{ch:02d}章" / "任务卡.md"
    if card_path.exists():
        set_step(book, ch, "plan", "done", "任务卡已就位")
        print(f"[plan] 第{ch}章任务卡已就位：{card_path}")
        return 0
    print(f"[plan] ✗ 没有第{ch}章任务卡：{card_path}")
    print("      卡体由总控写、出资人整段贴给作家会话；本工具不再自动造卡。")
    print("      可把卡体落成上面的文件后重跑 --step，或直接贴进作家会话（人手工转）。")
    set_step(book, ch, "plan", "fail", "缺任务卡，等人贴卡")
    return 1


def dispatch_writer(book: str, ch: int) -> int:
    """派作家：拼装填 + **正向任务卡** + 调 API + 落工作稿。

    2026-11-22 改造：不再只注入"别写错"的约束，而是强制注入
    任务卡（爽点/钩子/节奏/声纹锚点）+ 写作知识（怎么写好）+ 真实散文样本。
    这是把"写得好"变成流水线一环的核心。
    """
    sys.path.insert(0, str(HERE))
    from roles import dispatch  # noqa: E402
    book_dir = BOOKS / book

    # 1 细纲（负向：写什么）
    outlines = list((book_dir / "outlines").rglob(f"*第{ch}章*.md")) if (book_dir / "outlines").is_dir() else []
    outline = outlines[0].read_text(encoding="utf-8")[:3000] if outlines else "（未找到本章细纲，按总纲推进）"

    # 2 正向任务卡（写前门禁）——没有就当场生成初稿提示
    card_paths = [book_dir / "chapters" / f"第{ch:02d}章" / "任务卡.md",
                  book_dir / "chapters" / f"第{ch:02d}章_任务卡.md"]
    card = next((p.read_text(encoding="utf-8") for p in card_paths if p.exists()), "")
    if not card:
        # 2026-11-25 改：不再自动造卡（卡体由总控写、出资人整段贴）。这里只查卡在不在。
        print(f"[writer] 第{ch}章无任务卡 → 查卡文件（不自动生成）")
        if plan_card(book, ch) == 0:
            card_paths = [book_dir / "chapters" / f"第{ch:02d}章" / "任务卡.md"]
            card = card_paths[0].read_text(encoding="utf-8") if card_paths[0].exists() else ""
        if not card:
            # 2026-11-24 修（审核 R-06）：原来只警告一句「仅靠细纲」就照写。
            # 无卡 → positive_check 的「爽点未落地」永不触发 = 作家没有验收标准。
            print(f"[writer] ✗ 任务卡缺失 → 拒绝派作家：没有爽点/钩子规格等于没有验收标准")
            print("          卡体由总控写、出资人整段贴：或落到 chapters/第NN章/任务卡.md 后重跑 --step")
            set_ch_state(book, ch, "TODO", "任务卡缺失，须先定卡（scheduler --replan）")
            return 1

    # 2.5 第0道闸（2026-11-24）：卡里注入路径禁止手写——先验卡、再把生成的
    #     规范清单贴进 prompt。DB-143 就是把书2 作废范式手写进卡里酿成事故。
    try:
        sys.path.insert(0, str(HERE))
        import card_gate as cg  # noqa: E402
        g = cg.check(book, ch, "writer")
        if not g["ok"]:
            for e in g["errors"]:
                print(f"[writer] ✗ 第0道闸拒绝派卡：{e}")
            return 2
        v = cg.validate_card(book, card)
        if not v["ok"]:
            for x in v["off_list"]:
                print(f"[writer] ✗ 第0道闸拒绝派卡（卡内路径越界）：{x['path']} —— {x['reason']}")
            print("[writer] 修法：用 card_gate --block 重生成注入清单，不要手写路径")
            return 2
        inject_block = cg.render_injection_block(book, ch, "writer")
        print(f"[writer] 第0道闸通过（{len(g['paths'])} 条规范路径，style_skill={g['style_skill']}）")
    except ImportError:
        inject_block = ""
        print("[writer] ⚠ card_gate 模块缺失，第0道闸未运行")

    # 3 写作知识（正向规格，注入执行要点）
    know = book_dir / "bible" / "写作知识.md"
    know_text = know.read_text(encoding="utf-8")[:2500] if know.exists() else ""

    # 4 真实散文样本（Sudowrite 式：照句子学）
    # 2026-11-25 修：样本可能抽自已作废旧稿（书1 原15段全来自已删的第01-08章定稿）。
    # 文件顶部带 ⛔ 即视为停用，不注入；重抽新稿后移除旗标自动恢复。
    samples = book_dir / "bible" / "style_samples.md"
    if samples.exists():
        _raw = samples.read_text(encoding="utf-8")
        sample_text = "" if "⛔" in _raw else _raw[:2000]
    else:
        sample_text = ""

    # 2026-11-24 修（审核 B-06）：字数原写死「2600-3100」，书2 是 [2400,2600]
    # → 除名碑每章必超上限挂 P1。改成按书读 books.json 的 word_range。
    lo, hi = 2600, 3100
    try:
        cfg = json.loads((ENGINE / "03_配置" / "books.json").read_text(encoding="utf-8"))
        r = (cfg.get("books") or {}).get(book, {}).get("word_range")
        if isinstance(r, (list, tuple)) and len(r) == 2:
            lo, hi = int(r[0]), int(r[1])
    except Exception:
        pass
    # 2026-11-24 出资人定：续写必须拿到上一章全文（不是摘要）。起始章/续写章分开。
    # 2026-11-25 注意：本段只在 API 模式生效；books.json api_enabled=false 时
    # 会话级作家拿不到这里拼的 messages——接笔点靠任务卡「上一章末三行」字段
    # 与作家 SKILL 的读章末硬指令（见 novel-writer-constraint）。
    prev_text = ""
    if ch > 1:
        for sub in ("chapters", "chapters/定稿归档"):
            for suf in ("", "_最终定稿"):
                pp = book_dir / sub / f"第{ch-1:02d}章{suf}.md"
                if pp.is_file() and pp.stat().st_size > 200:
                    prev_text = pp.read_text(encoding="utf-8")
                    break
            if prev_text:
                break
    if ch == 1:
        prev_block = ("【本章是起始章·无前章】开篇第一句必须是人生隐喻或景语定调，"
                      "按对标DNA的『首句即隐喻』写，不许报幕式『某月某日某地』。\n\n")
    elif prev_text:
        prev_block = (f"【上一章（第{ch-1}章）全文·续写依据，逐字照接，不许另起炉灶】\n"
                      f"{prev_text}\n\n"
                      f"**这是续写不是新开篇**：从上一章最后一幕、最后一个未解之钩接下去；"
                      f"复用上一章已立的意象/物证/人物语气，禁止重复开篇定调、禁止换视角习惯。\n\n")
    else:
        prev_block = (f"【上一章（第{ch-1}章）正文缺失】没拿到前章全文，这是异常；"
                      f"按 narrative_momentum 的摘要续写，并在交付时声明未拿到前章原文。\n\n")

    # 定向伏笔提醒（2026-11-25 三模型化）：按 type 分流，不一律催回收。
    # identity_secret→本章加重回收；through_object→本章加重点让它再出现；single_beat→不提示。
    fs_block = ""
    try:
        sys.path.insert(0, str(HERE))
        import backfill as _bf  # noqa: E402
        due = _bf.foreshadow_due(book, ch)
        lines = []
        for x in due.get("due", []):
            lines.append(f"【本章回收·必须加重（砸在某人身上，不是解释）】{x['id']}：{x['content']}｜{x['notes']}")
        for x in due.get("near", []):
            lines.append(f"【{x['in']}章后回收，本章先铺垫】{x['id']}：{x['content']}")
        for x in due.get("highlight", []):
            lines.append(f"【贯穿物·本章让它再出现一次，不揭示不回收】{x['id']}：{x['content']}")
        if lines:
            fs_block = ("【本章伏笔窗口（foreshadow.json 真源按类型算出，照做）】\n"
                        + "\n".join(lines) + "\n\n")
            print(f"[writer] 伏笔提醒：回收{len(due.get('due',[]))} / 近回收{len(due.get('near',[]))} / 加重点{len(due.get('highlight',[]))}")
    except Exception as e:
        print(f"[writer] ⚠ 伏笔提醒未生成：{e}")

    task = (
        f"写第{ch}章正文（约{lo}-{hi}字，**这是本书硬区间，超了闸门直接拦**）。你是按任务卡执行的小说家："
        f"**先把任务卡里的爽点写出来、章末钩子卡在冲突点、节奏长短交错**，再满足细纲与合规。\n\n"
        f"{prev_block}{fs_block}"
        f"{inject_block}\n\n"
        f"【本章任务卡·正向规格（最高优先级）】\n{card}\n\n"
        f"【写作知识·执行要点（爽点密度/钩子/节奏/信息释放）】\n{know_text}\n\n"
        f"【声纹样本·照真实句子学，不是照形容词学】\n{sample_text}\n\n"
        f"【本章细纲·写什么】\n{outline}\n\n"
        f"记住：工具全绿≠好章。读者看完要想『然后呢』。只输出正文。"
    )
    print(f"[writer] 调用作家 API（{book} 第{ch}章；{'续写·已注入上一章全文' if prev_text else ('起始章' if ch==1 else '前章缺失')}；注入任务卡+写作知识+声纹样本）…")
    out = dispatch("writer", task, book_dir, max_tokens=8000, chapter=ch)
    if is_dry(out):
        dry_notice("writer", out)
        return 0
    if not out.get("ok"):
        print(f"[writer] ✗ 失败: {out.get('error')}")
        set_ch_state(book, ch, "TODO", "作家调用失败，下轮重试")
        return 1
    text = out["text"].strip()
    # 2026-11-25：剥离模型吐出的规划元信息（戏核三行/修改说明/任务卡前言），只留正文落盘
    try:
        sys.path.insert(0, str(HERE))
        import engine_io as _io  # noqa: E402
        text, cut = _io.strip_preamble(text)
        if cut > 0:
            print(f"[writer] 已剥离规划元信息 {cut} 字，正文 {len(text)} 字")
        # 清除 Markdown 强调标记（模型爱用 **/* 表内心戏，world_check 报 P0）
        text, mcut = _io.clean_md_emphasis(text)
        if mcut > 0:
            print(f"[writer] 已清除 Markdown 强调标记 {mcut} 处")
    except Exception as e:
        print(f"[writer] ⚠ 元信息剥离失败（按原文落盘）: {e}")
    # 只写工作稿，不碰定稿归档
    target = book_dir / "chapters" / f"第{ch:02d}章.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    # 2026-11-24 修（审核 B-05 第二道保险）：写前备份旧稿，绝不静默覆盖
    if target.is_file() and target.stat().st_size > 500:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak = ENGINE / "98_归档" / "覆盖前" / f"第{ch:02d}章_{ts}.md"
        bak.parent.mkdir(parents=True, exist_ok=True)
        bak.write_bytes(target.read_bytes())
        print(f"[writer] 旧稿已备份 → {bak.relative_to(ENGINE)}")
    target.write_text(text, encoding="utf-8")
    set_step(book, ch, "draft", "done", f"{len(text)}字 档位{out.get('tier_used')}")
    print(f"[writer] ✓ 落盘 {target.name}（{len(text)}字，档位{out.get('tier_used')}）")

    # 2026-11-25：正文落盘即跑「回填候选」（dry=True，只读不写真源）。
    # 闭环点在这：机器把「本章埋了哪条伏笔、哪条该回收、continuity 该记什么」算成候选落 evidence，
    # 交人/定向注入确认后才改 foreshadow.json / chapter_continuity.json。
    # 不接这一步，回填层就只在 auto_refine 里活着，主链永远是空的。
    try:
        sys.path.insert(0, str(HERE))
        import backfill as _bf  # noqa: E402
        cand = {"book": book, "chapter": ch, "dry": True,
                "foreshadow": _bf.backfill_foreshadow(book, ch, text, dry=True),
                "continuity": _bf.backfill_continuity(book, ch, text, dry=True)}
        ev = book_dir / "evidence"
        ev.mkdir(parents=True, exist_ok=True)
        ep = ev / f"backfill_candidates_第{ch:02d}章_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        ep.write_text(json.dumps(cand, ensure_ascii=False, indent=1), encoding="utf-8")
        fs_ = cand["foreshadow"]
        cc_ = cand["continuity"]
        print(f"[writer] 回填候选 → {ep.name}（埋候选{len(fs_.get('planted_candidates', []))}"
              f" / 回收到期{len(fs_.get('recover_due', []))} / continuity 有变{bool(cc_.get('changed'))}）")
    except Exception as e:  # noqa: BLE001
        print(f"[writer] ⚠ 回填候选未生成：{e}")
    return 0


def dispatch_qc(book: str, ch: int) -> int:
    """派质检：只读，出报告落 evidence。"""
    sys.path.insert(0, str(HERE))
    from roles import dispatch  # noqa: E402
    book_dir = BOOKS / book
    texts = []
    for s in ("", "_最终定稿"):
        p = book_dir / "chapters" / f"第{ch:02d}章{s}.md"
        if p.is_file():
            texts.append(p.read_text(encoding="utf-8"))
            break
    if not texts:
        print("[qc] 无正文可审")
        return 1
    out = dispatch("qc", f"审第{ch}章。正文如下：\n\n{texts[0][:12000]}", book_dir, max_tokens=4000, chapter=ch)
    if is_dry(out):
        dry_notice("qc", out)
        return 0
    evdir = book_dir / "evidence"
    evdir.mkdir(parents=True, exist_ok=True)
    report = evdir / f"qc_第{ch:02d}章_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
    report.write_text(out.get("text", "（质检失败）"), encoding="utf-8")
    set_step(book, ch, "qc", "done", report.name)
    print(f"[qc] ✓ 报告落盘 {report.name}")
    return 0


def _write_revision_audit(book: str, ch: int, mode: str, feedback: str, out: dict,
                          style: str, gate: str, positive: str,
                          diff_result: dict | None = None) -> None:
    """返稿审计：谁改/怎么改/过没过门禁/动了哪几段，全落盘（用户要可追溯）。"""
    d = HERE.parent / "02_书库" / book / "evidence"
    d.mkdir(parents=True, exist_ok=True)
    rec = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "book": book, "chapter": ch, "mode": mode,
           "executor": "reviser岗", "model": out.get("model", ""),
           "tier": out.get("tier_used", ""), "temperature": out.get("temperature", 0.3),
           "feedback": feedback[:2000],
           "gates": {"style_guard": style, "gate_all": gate, "positive_check": positive},
           "paragraph_diff": diff_result,  # 段落级改动证据：动了哪几段一目了然
           "note": "风格锁死返修；三关全过才交回人审"}
    p = d / f"revision_第{ch:02d}章_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[revision] 审计落盘 {p.name}")


def _keep_reject(book: str, ch: int, new_file: Path, why: str) -> None:
    """返稿被拒也留一份到 98_归档/返稿作废/（2026-11-24）。

    起因：第4章连返 4 次，每次都"正文未留返稿"→ 事后没法查"模型到底改了什么、
    为什么还不过 P1"。诊断信息不该随返稿一起删掉。
    """
    try:
        dst_dir = ENGINE / "98_归档" / "返稿作废"
        dst_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(new_file, dst_dir / f"{book}_第{ch:02d}章_{ts}_{why.replace('/', '_')}.md")
        print(f"[revision] 返稿已留档 → 98_归档/返稿作废/（{why}）")
    except Exception as e:
        print(f"  [keep_reject] 留档失败: {e}")
    new_file.unlink(missing_ok=True)


def dispatch_revision(book: str, ch: int) -> int:
    """按用户反馈改稿：返修岗执行（风格锁死）→ 三关门禁 → 落审计。"""
    sys.path.insert(0, str(HERE))
    from roles import dispatch  # noqa: E402
    book_dir = BOOKS / book
    fb_files = sorted(FEEDBACK.glob(f"feedback_{book}_第{ch:02d}章_*.md"))
    if not fb_files:
        print("[revision] 无反馈文件")
        return 1
    # 失败计数上限：先看已试次数，≥3 停手告警，绝不调模型（省成本，防第4章那种连返5次）
    fb = fb_files[-1]
    used = get_attempts(fb)
    if used >= REVISION_MAX_ATTEMPTS:
        msg = (f"[revision] ⚠ {book}::第{ch}章 已连返 {used} 次（上限 {REVISION_MAX_ATTEMPTS}），"
               f"停手不再调模型，等人工处理。反馈 {fb.name} 保持未消费。")
        print(msg)
        set_ch_state(book, ch, "REVISION", f"返修连返 {used} 次达上限，停手等人工（未调模型）")
        return 3
    import os as _os  # noqa: PLC0415
    if _os.environ.get("NOVEL_DRY") == "1":
        print(f"[dry] 返修计数不落盘（已试 {used} 次），跳过模型与状态写入")
        return 0
    n = bump_attempt(fb)
    print(f"[revision] 返修尝试 {n}/{REVISION_MAX_ATTEMPTS}（反馈 {fb.name}）")
    feedback = fb.read_text(encoding="utf-8")
    outline = ""
    outlines = list((book_dir / "outlines").rglob(f"*第{ch}章*.md")) if (book_dir / "outlines").is_dir() else []
    if outlines:
        outline = outlines[0].read_text(encoding="utf-8")[:3000]
    # 现有工作稿（保留原始字节：read_text 会把 CRLF 归一成 LF，会让 md5 漂移）
    cur_text = ""
    cur_bytes = b""
    for s in ("", "_最终定稿"):
        p = book_dir / "chapters" / f"第{ch:02d}章{s}.md"
        if p.is_file():
            cur_bytes = p.read_bytes()
            cur_text = cur_bytes.decode("utf-8")
            break
    # 定点修复 vs 整章重写（2026-11-22 补，对标 Inkwell）：
    # 反馈里能定位到具体句段（含"第N段/某句/这个词"等定位词）→ 定点改，只改相关段落；
    # 否则（"整体不行/开头太慢/重写"）→ 整章重写。避免为了一个小问题浪费整章。
    import re  # noqa: E402
    locators = ["第", "段", "句", "开头", "结尾", "这句", "那句", "这句", "词", "行", "「", "“"]
    is_local = any(k in feedback for k in locators) and not any(
        k in feedback for k in ("整章", "重写", "全部", "从头", "重新写"))
    if is_local:
        task = (f"对第{ch}章做**定点修复**：用户指出了具体问题位置，只改相关句段，"
                f"其余部分一字不动，改完检查上下文衔接。\n\n"
                f"【用户反馈（定位到具体问题）】\n{feedback}\n\n"
                f"【现稿（保持未提及部分原样）】\n{cur_text[:10000]}")
        mode = "定点"
    else:
        task = (f"重写第{ch}章。用户明确不满意，按反馈逐条改，不许只挪位置。\n\n"
                f"【用户反馈（最高优先级）】\n{feedback}\n\n【细纲】\n{outline}\n\n【现稿】\n{cur_text[:10000]}")
        mode = "整章"
    # 改前稿存档（文风守卫要比对"改前 vs 改后"，防乱改风格）
    # 干跑时不落任何临时稿（NOVEL_DRY=1 只拼 messages，不产生副作用）
    import os as _os  # noqa: PLC0415
    dry = _os.environ.get("NOVEL_DRY") == "1"
    before_file = HERE.parent / "99_临时" / f"revision_before_{book}_ch{ch:02d}.md"
    if not dry:
        before_file.parent.mkdir(parents=True, exist_ok=True)
        before_file.write_bytes(cur_bytes)

    print(f"[revision] 模式={mode}修复（返修岗，风格锁死，温度0.3）")
    # 用 reviser 岗：它注入完整风格资产（声纹/范式/DNA/正面样本），并锁死不许改风格
    out = dispatch("reviser", task, book_dir, max_tokens=8000, chapter=ch)
    if is_dry(out):
        dry_notice("reviser", out)
        before_file.unlink(missing_ok=True)  # 干跑不留临时稿
        return 0
    if not out.get("ok"):
        print(f"[revision] ✗ 失败: {out.get('error')}")
        before_file.unlink(missing_ok=True)
        return 1
    new_text = out["text"].strip()
    target = book_dir / "chapters" / f"第{ch:02d}章.md"

    # ---- 改后立即过三关（用户硬需求：风格/手法一致 + 所有质检伏笔指纹过关）----
    new_file = HERE.parent / "99_临时" / f"revision_after_{book}_ch{ch:02d}.md"
    new_file.write_text(new_text, encoding="utf-8")
    import subprocess  # noqa: E402
    style_r = subprocess.run([sys.executable, str(HERE / "gates" / "style_guard.py"),
                              "--before", str(before_file), "--after", str(new_file)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("[revision] 文风守卫:", "通过" if style_r.returncode == 0 else "不通过")
    print((style_r.stdout or "")[-800:])

    # 文风不过 → 直接打回，正文不落盘，反馈不消费（还能重新返稿）
    if style_r.returncode != 0:
        print("[revision] ✗ 风格漂移，返稿作废（正文未落盘）。请重新反馈或换更稳的模型。")
        _write_revision_audit(book, ch, mode, feedback, out, style="FAIL", gate="SKIP", positive="SKIP")
        set_ch_state(book, ch, "REVISION", "返稿风格漂移作废，反馈保留")
        _keep_reject(book, ch, new_file, "style=FAIL")
        before_file.unlink(missing_ok=True)
        return 1

    # 段落级 diff：动了哪几段一目了然（用户要看"有没有偷偷改风格外的内容"）
    diff_result = None
    try:
        dr = subprocess.run([sys.executable, str(HERE / "gates" / "paragraph_diff.py"),
                             "--before", str(before_file), "--after", str(new_file), "--json"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        diff_result = json.loads(dr.stdout) if dr.returncode == 0 else None
        if diff_result:
            print(f"[revision] 段落diff: 改前{diff_result['before_paras']}段/改后{diff_result['after_paras']}段，"
                  f"保留{diff_result['kept']} 删{diff_result['deleted']} 增{diff_result['added']} "
                  f"改{diff_result['modified']}（改动率{diff_result['changed_ratio']:.0%}）")
    except Exception:
        pass

    # 风格过关 → 临时落盘跑后两关；任一不过必须还原原稿（承诺"不过不落盘"要真的成立）
    target.write_text(new_text, encoding="utf-8")
    try:
        gate_rc = run_gate(book, ch)
        pos_rc = run_positive_check(book, ch)
    except BaseException:
        target.write_bytes(cur_bytes)
        raise
    print(f"[revision] gate={gate_rc} positive={pos_rc}")

    # 审计落盘（谁改/模式/反馈/用了什么模型/三关结果）
    gate_p1 = latest_gate_p1(book, ch)
    # 2026-11-25 修（C4）：gate 已改「P1>0 一律 exit=2」，exit=1 不再产生。
    # 原 (gate_rc==1 and gate_p1==0) 是旧「有条件放行」口径的死码，删掉。
    gate_pass = (gate_rc == 0)
    audit_ok = gate_pass and (pos_rc in (0,))
    _write_revision_audit(book, ch, mode, feedback, out,
                          style="PASS", gate="PASS" if gate_pass else f"FAIL(P1={gate_p1})",
                          positive="PASS" if pos_rc == 0 else "FAIL",
                          diff_result=diff_result)
    if not audit_ok:
        target.write_bytes(cur_bytes)   # 字节级还原原稿，正式位置不留返稿，md5 不变
        print("[revision] ⚠ 后两关未过 → 原稿已还原，正文未留返稿，反馈保留，状态回 REVISION")
        set_ch_state(book, ch, "REVISION", f"返稿三关未全过 gate={gate_rc} positive={pos_rc}，反馈保留")
        _keep_reject(book, ch, new_file, f"gate={gate_rc}/p1={gate_p1}/positive={pos_rc}")
        before_file.unlink(missing_ok=True)
        return 1

    # 三关全过 → 消费反馈，状态回 DRAFTING（下一步正常 gate→QC→人审）
    for f in fb_files:
        clear_attempt(f)  # 成功则清掉计数旁车文件
        f.rename(f.with_suffix(".md.done"))
    set_step(book, ch, "draft", "done", f"返稿{mode}修复+三关通过")
    set_ch_state(book, ch, "DRAFTING", "返稿三关全过，重走 gate+QC+人审")
    before_file.unlink(missing_ok=True)
    new_file.unlink(missing_ok=True)
    print(f"[revision] ✓ 返稿三关全过 {target.name}，反馈已消费，重走流程")
    return 0


def latest_gate_p1(book: str, ch: int) -> int:
    """读最新一份 gate 证据里的 P1 总数。P1=务必改，不能靠 exit=1 蒙过去。

    2026-11-24 修（审核 R-04）：原来只按 mtime 取最新，不比对正文 md5。
    改稿后没重跑 gate，就会拿旧证据的 P1 判新正文（旧 P1=0 + 新稿变差 = 直接放进 QC）。
    现在跳过 md5 对不上的旧证据；全都对不上 → 返回 99（调用方当作「无证据，先跑 gate」）。
    """
    ds = list((BOOKS / book / "evidence").glob(f"{book}_第{ch:02d}章_*.json"))
    if not ds:
        return 99
    cur = chapter_md5_of(book, ch)
    for p in sorted(ds, key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            ev = str(d.get("md5") or "")
            if cur and ev and ev[:12].upper() != cur[:12].upper():
                continue
            return int((d.get("tot") or {}).get("p1", 99))
        except Exception:
            continue
    return 99


def run_gate(book: str, ch: int) -> int:
    """调统一 gate 入口（负向：别写错）。"""
    import subprocess  # noqa: E402
    r = subprocess.run([sys.executable, str(HERE / "gates" / "gate.py"),
                        "--book", book, "--chapter", str(ch)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout[-1500:])
    set_step(book, ch, "gate", "done" if r.returncode in (0, 1) else "fail", f"exit={r.returncode}")
    return r.returncode


def run_positive_check(book: str, ch: int) -> int:
    """调正向兑现检查（爽点/钩子/节奏有没有写到位）。0过 / 1有P1 / 2无正文。"""
    import subprocess  # noqa: E402
    r = subprocess.run([sys.executable, str(HERE / "gates" / "positive_check.py"),
                        "--book", book, "--chapter", str(ch)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout[-1200:])
    set_step(book, ch, "positive", "done" if r.returncode == 0 else "fail", f"exit={r.returncode}")
    return r.returncode


def loop(book: str, chapter: int, once: bool = False, interval: int = 60) -> int:
    # 2026-11-25 修（C16）：api_enabled=false 时 --loop 只会空转——
    # step() 里所有产出步都停在 dry，循环却永远不停。禁用即拒进，不留假运行。
    import json as _json  # noqa: PLC0415
    try:
        _cfg = _json.loads((ENGINE / "03_配置" / "books.json").read_text(encoding="utf-8"))
        _on = bool(_cfg.get("books", {}).get(book, {}).get(
            "api_enabled", _cfg.get("api_enabled", True)))
    except Exception:
        _on = True
    if not _on:
        print(f"[loop] 拒绝进入：books.json api_enabled=false（会话级 Agent 模式）")
        print("       正文/质检由会话产出，引擎只跑 gate/positive/seal；不空转 24h")
        return 2
    print(f"[loop] {book} 第{chapter}章，间隔{interval}s（人审闸会自动停）")
    n = 0
    while True:
        step(book, chapter)
        n += 1
        if once:
            break
        time.sleep(interval)
    return 0


def rewrite(book: str, ch: int, reason: str = "") -> int:
    """重写任意章（含已封版）：归档旧稿 → 重定任务卡 → 状态回 DRAFTING → 重走全流程。

    这是用户第4点诉求的实现：能重写第3章/第4章，不是只能续写。
    - 旧稿（无论工作稿还是定稿归档）先移入 chapters/第NN章/_旧稿归档/，不删
    - 已封版章的 approved 标记按 md5 命名，重写后新 md5 天然让旧标记失效，无需手动清
    - 状态机强制回退（SEALED 也能重写）
    """
    import shutil  # noqa: E402
    book_dir = BOOKS / book
    archive_dir = book_dir / "chapters" / f"第{ch:02d}章" / "_旧稿归档"
    # 1 找旧稿（工作稿/定稿都收）
    olds = []
    for sub in ("chapters", "chapters/定稿归档"):
        for suffix in ("", "_最终定稿"):
            p = book_dir / sub / f"第{ch:02d}章{suffix}.md"
            if p.is_file():
                olds.append(p)
    if not olds:
        print(f"[rewrite] 第{ch}章没有可重写的正文")
        return 2
    archive_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    for p in olds:
        dst = archive_dir / f"{p.stem}_{ts}.md"
        # 2026-11-24 修：定稿归档文件是只读的（R-03 阻止层），直接 move 会
        # PermissionError；先解锁只读再移。目标同名时加序号，避免已存在报错。
        _chmod(p, readonly=False)
        n = 1
        while dst.exists():
            dst = archive_dir / f"{p.stem}_{ts}_{n}.md"
            n += 1
        shutil.move(str(p), str(dst))
        print(f"[rewrite] 旧稿归档 {p.name} → {dst.name}")
    # 2 原因落盘（作为 agent 重定卡 + 作家重写的输入）
    if reason:
        rp = book_dir / "chapters" / f"第{ch:02d}章" / "重写原因.md"
        rp.write_text(f"# 第{ch}章重写原因\n\n{datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n{reason}\n", encoding="utf-8")
    # 3 状态强制回退
    set_ch_state(book, ch, "DRAFTING", f"重写（原因：{reason or '未填写'}）→ 重定任务卡+重走 gate+人审")
    # 4 agent 重定任务卡
    plan_card(book, ch, force=True)
    print(f"[rewrite] ✓ 第{ch}章已回到 DRAFTING，下一步 --step {ch} 派作家重写")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="24h流水线状态机")
    ap.add_argument("--book", help="书名（--audit-all 全库日检时不需要）")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--steps", type=int, metavar="CH", help="看该章的Step级检查点（崩溃恢复用）")
    ap.add_argument("--step", type=int, metavar="CH")
    ap.add_argument("--rewrite", type=int, metavar="CH", help="重写任意章（含已封版），旧稿归档后重走全流程")
    ap.add_argument("--reason", default="", help="重写原因（配合 --rewrite）")
    ap.add_argument("--replan", type=int, metavar="CH", help="只重定该章任务卡（爽点/钩子由agent重出）")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--once-run", action="store_true")
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--reset-state", action="store_true")
    ap.add_argument("--sync", action="store_true", help="把 定稿归档/ 的实际章回填进 pipeline（不改已有记录）")
    ap.add_argument("--audit-sealed", action="store_true", help="体检：状态说已封、但闸门不给过的章")
    ap.add_argument("--audit-all", action="store_true", help="全库 md5 日检：封版台账12条 vs 定稿归档现文件（只读）")
    ap.add_argument("--replace-chapter", type=int, metavar="N", help="替换已归档第 N 章（唯一合规写入口）")
    ap.add_argument("--checkout", type=int, metavar="N", help="把归档第 N 章检出到工作位（返修前必做）")
    ap.add_argument("--from", dest="src", metavar="PATH", help="配合 --replace-chapter 的新稿路径")
    a = ap.parse_args()
    if a.audit_all:
        return audit_all()
    if not a.book:
        print("✗ 除 --audit-all 外，其余命令必须给 --book <书名>"); return 2
    if a.reset_state:
        def _reset(s):
            s["chapters"] = {k: v for k, v in s["chapters"].items()
                             if not k.startswith(a.book + "::")}
        mutate_state(_reset)
        print(f"✓ 已重置 {a.book} 的 pipeline 状态")
        return 0
    if a.status:
        show_status(a.book)
        return 0
    if a.sync:
        return sync_from_disk(a.book)
    if a.audit_sealed:
        return audit_sealed(a.book)
    if a.replace_chapter:
        if not a.src:
            print("✗ --replace-chapter 需要 --from <新稿路径>")
            return 2
        return replace_chapter(a.book, a.replace_chapter, a.src)
    if a.checkout:
        return checkout_chapter(a.book, a.checkout)
    if a.steps:
        show_steps(a.book, a.steps)
        return 0
    if a.rewrite:
        return rewrite(a.book, a.rewrite, a.reason)
    if a.replan:
        return plan_card(a.book, a.replan, force=True)
    if a.step:
        return step(a.book, a.step)
    if a.loop:
        return loop(a.book, a.chapter, a.once_run, a.interval)
    print("用 --status / --step N / --loop --chapter N")
    return 2


if __name__ == "__main__":
    sys.exit(main())
