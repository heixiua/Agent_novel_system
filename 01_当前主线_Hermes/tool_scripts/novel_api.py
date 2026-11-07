# -*- coding: utf-8 -*-
"""
novel_api.py — 插件与命令行共用的 JSON 接口层

为什么需要它：现有 13 个脚本是「给人看的」，只会 print 中文段落，界面没法
解析。这一层把同一批操作包成 JSON 动作，插件（HTTP→subprocess）和命令行
（python novel_api.py status）走的是同一份实现——不是两套逻辑。

约定：
    - stdout 只输出一个 JSON 对象；人类可读的日志走 stderr
    - 进度用 __NOVEL__ {"step":...,"percent":...,"message":...} 单行上报
    - 每个动作必须能被单独调用（插件的一个按钮 = 一个动作）

动作一览：
    ping                 健康检查
    books                书单 + 活动书
    status [--book X]    进度/事实/伏笔风险（= book_context.refresh_status 的 JSON 版）
    chapters [--book X]  章节清单（草稿+定稿）
    read --chapter N     读一章正文
    outline --chapter N  只生成细纲
    write --chapter N    只写正文（需已有细纲，否则先出细纲）
    check --chapter N    world_check + style_audit 结构化结果
    pipeline --chapter N 完整流程（细纲→正文→质检→润色→归档→追踪）
    init-book --title ... --genre ...
    rules [--book X]     读规则
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
HERMES_ROOT = TOOL_DIR.parent
sys.path.insert(0, str(TOOL_DIR))

# 结构化进度上报：插件端按这一行前缀解析
EVENT_PREFIX = '__NOVEL__'


def emit(step: str = '', percent: int | None = None, message: str = '') -> None:
    payload = {}
    if step:
        payload['step'] = step
    if percent is not None:
        payload['percent'] = percent
    if message:
        payload['message'] = message
    print(EVENT_PREFIX + ' ' + json.dumps(payload, ensure_ascii=False), flush=True)


def say(msg: str) -> None:
    """人类可读日志 → stderr，不污染 JSON stdout。"""
    print(msg, file=sys.stderr, flush=True)


def out(payload: dict) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def fail(message: str) -> int:
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
    return 1


# ---------------------------------------------------------------- 基础查询
def _bc():
    import book_context as bc
    return bc


def action_ping() -> int:
    import book_context as bc
    books = bc.list_books()
    active = None
    try:
        active = bc.active_book()
    except Exception:
        pass
    return out({"ok": True, "version": 1, "books": books, "activeBook": active,
                "hermesRoot": str(HERMES_ROOT)})


def action_books() -> int:
    import book_context as bc
    books = []
    try:
        active = bc.active_book()
    except Exception:
        active = None
    for name in bc.list_books():
        meta = bc.book_meta(name)
        books.append({
            "name": name,
            "active": name == active,
            "genre": meta.get("genre", ""),
            "protagonist": meta.get("protagonist", ""),
            "phase": meta.get("phase", ""),
            "idea": meta.get("one_line_idea", ""),
        })
    return out({"ok": True, "books": books, "active": active})


def action_status(book: str | None) -> int:
    """进度 + 事实库 + 伏笔风险。全部现算，不读缓存。"""
    import book_context as bc
    name = book or bc.active_book()
    meta = bc.book_meta(name)
    latest = bc.latest_chapter(name)
    next_ch = latest + 1

    # 下一步那章的三个产物是否已存在 —— 界面用它画步骤条
    outline_p = bc.outline_dir(name) / f"细纲_{next_ch:02d}章.md"
    draft_p = bc.chapters_dir(name) / f"第{next_ch:02d}章.md"
    final_p = bc.archive_dir(name) / f"第{next_ch:02d}章_最终定稿.md"
    next_state = {
        "chapter": next_ch,
        "outline": outline_p.exists(),
        "draft": draft_p.exists(),
        "final": final_p.exists(),
    }

    facts_total = facts_current = 0
    fp = bc.facts_db_path(name)
    if fp.exists():
        conn = sqlite3.connect(fp)
        try:
            facts_total = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            facts_current = conn.execute(
                "SELECT COUNT(*) FROM facts WHERE is_current=1").fetchone()[0]
        finally:
            conn.close()

    entities = 0
    foreshadows = []
    tp = bc.tracking_db_path(name)
    if tp.exists():
        conn = sqlite3.connect(tp)
        conn.row_factory = sqlite3.Row
        try:
            entities = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            for r in conn.execute(
                    "SELECT code, content, status, mentioned, planted_chapter "
                    "FROM foreshadows WHERE status NOT IN ('resolved','abandoned')"):
                last = r["planted_chapter"] or 0
                raw = r["mentioned"]
                if isinstance(raw, int):
                    last = max(last, raw)
                elif raw:
                    for tok in str(raw).replace("，", ",").split(","):
                        tok = tok.strip()
                        if tok.isdigit():
                            last = max(last, int(tok))
                gap = max(0, latest - last)
                risk = ("high" if gap >= 15 else "medium" if gap >= 8
                        else "low" if gap <= 3 else "normal")
                foreshadows.append({
                    "id": r["code"] or "?",
                    "content": (r["content"] or "")[:60],
                    "status": r["status"],
                    "gapChapters": gap,
                    "risk": risk,
                })
        except sqlite3.OperationalError:
            pass
        finally:
            conn.close()
    foreshadows.sort(key=lambda f: -f["gapChapters"])

    return out({
        "ok": True,
        "book": name,
        "meta": {
            "genre": meta.get("genre", ""),
            "protagonist": meta.get("protagonist", ""),
            "phase": meta.get("phase", ""),
            "idea": meta.get("one_line_idea", ""),
            "pendingDecisions": meta.get("pending_decisions", []),
        },
        "progress": {"latestChapter": latest, "nextChapter": next_ch,
                     "nextState": next_state},
        "facts": {"total": facts_total, "current": facts_current},
        "entities": entities,
        "foreshadows": foreshadows,
        "paths": {"bookRoot": str(bc.book_root(name))},
    })


def action_chapters(book: str | None) -> int:
    import book_context as bc
    name = book or bc.active_book()
    items = []
    for kind, d in (("draft", bc.chapters_dir(name)), ("final", bc.archive_dir(name))):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            m = re.search(r"第(\d{1,3})章", f.stem)
            if not m:
                continue
            # 中文字数：界面显示「第5章 3.2k」，比只有章号信息量大
            try:
                cn = len(re.findall(r"[\u4e00-\u9fff]", f.read_text(encoding="utf-8")))
            except OSError:
                cn = 0
            items.append({
                "chapter": int(m.group(1)),
                "kind": kind,
                "file": f.name,
                "chineseChars": cn,
                "bytes": f.stat().st_size,
                "mtime": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
            })
    items.sort(key=lambda x: (x["chapter"], x["kind"]))
    return out({"ok": True, "book": name, "chapters": items})


def action_read(book: str | None, chapter: int) -> int:
    import book_context as bc
    name = book or bc.active_book()
    cands = [
        bc.archive_dir(name) / f"第{chapter:02d}章_最终定稿.md",
        bc.chapters_dir(name) / f"第{chapter:02d}章.md",
        bc.archive_dir(name) / f"第{chapter:02d}章.md",
    ]
    for p in cands:
        if p.exists():
            text = p.read_text(encoding="utf-8")
            body = text.split("```json")[0].strip()
            cn = len(re.findall(r"[\u4e00-\u9fff]", body))
            return out({"ok": True, "book": name, "chapter": chapter,
                        "file": p.name, "text": body, "chineseChars": cn})
    return fail(f"找不到第{chapter}章")


def action_rules(book: str | None) -> int:
    import book_context as bc
    name = book or bc.active_book()
    return out({"ok": True, "book": name, "rules": bc.load_rules(name)})


# ---------------------------------------------------------------- 生产动作
def _run_script(script: str, args: list, env_extra: dict | None = None) -> tuple[int, str, str]:
    """跑一个既有脚本，返回 (rc, stdout, stderr)。"""
    cmd = [sys.executable, "-X", "utf8", str(TOOL_DIR / script)] + args
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=str(TOOL_DIR), env=env)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def action_outline(book: str | None, chapter: int) -> int:
    import book_context as bc
    name = book or bc.active_book()
    target = bc.outline_dir(name) / f"细纲_第{chapter:02d}章.md"
    if target.exists():
        return out({"ok": True, "skipped": True, "file": str(target),
                    "note": "细纲已存在，跳过生成"})
    emit("outline", 10, f"正在生成第{chapter}章细纲")
    say(f"生成第{chapter}章细纲…")
    rc, so, se = _run_script("hermes_pipeline.py",
                             ["--chapter", str(chapter), "--only-outline"])
    emit("outline", 100, "细纲完成" if target.exists() else "细纲可能未生成")
    if not target.exists():
        return fail(f"细纲未生成 (rc={rc}): {(se or so)[-500:]}")
    return out({"ok": True, "file": str(target), "chapter": chapter})


def action_write(book: str | None, chapter: int) -> int:
    import book_context as bc
    name = book or bc.active_book()
    outline = bc.outline_dir(name) / f"细纲_第{chapter:02d}章.md"
    if not outline.exists():
        return fail(f"缺少细纲：{outline.name}，请先生成细纲")
    target = bc.chapters_dir(name) / f"第{chapter:02d}章.md"
    emit("write", 15, f"正在撰写第{chapter}章")
    say(f"撰写第{chapter}章正文…")
    rc, so, se = _run_script("hermes_pipeline.py",
                             ["--chapter", str(chapter), "--only-write"])
    if not target.exists():
        return fail(f"正文未生成 (rc={rc}): {(se or so)[-500:]}")
    cn = len(re.findall(r"[\u4e00-\u9fff]", target.read_text(encoding="utf-8")))
    emit("write", 100, f"正文 {cn} 字")
    return out({"ok": True, "file": str(target), "chineseChars": cn})


def action_check(book: str | None, chapter: int) -> int:
    import book_context as bc
    name = book or bc.active_book()
    cands = [bc.chapters_dir(name) / f"第{chapter:02d}章.md",
             bc.archive_dir(name) / f"第{chapter:02d}章_最终定稿.md"]
    src = next((p for p in cands if p.exists()), None)
    if src is None:
        return fail(f"找不到第{chapter}章正文")
    emit("check", 40, "world_check 检查中")
    rc, so, se = _run_script("world_check.py", ["--file", str(src)])
    report = None
    start = so.find("{")
    if start >= 0:
        try:
            report = json.loads(so[start:])
        except json.JSONDecodeError:
            report = None
    emit("check", 100, "检查完成")
    return out({"ok": True, "file": str(src), "worldCheck": report,
                "raw": None if report else (so or se)[-1500:]})


def action_pipeline(book: str | None, chapter: int) -> int:
    import book_context as bc
    name = book or bc.active_book()
    emit("pipeline", 5, f"第{chapter}章全流程开始")
    say("全流程：细纲→正文→质检→润色→归档→追踪")
    rc, so, se = _run_script("hermes_pipeline.py",
                             ["--chapter", str(chapter), "--auto"])
    emit("pipeline", 100, "完成" if rc == 0 else "失败")
    if rc != 0:
        return fail(f"流程失败 rc={rc}: {(se or so)[-800:]}")
    return out({"ok": True, "chapter": chapter, "tail": (se or so)[-1200:]})


def action_init_book(args) -> int:
    import book_context as bc
    cli = ["--title", args.title, "--genre", args.genre,
           "--protagonist", args.protagonist, "--idea", args.idea]
    if args.bench:
        cli += ["--bench", args.bench]
    emit("init", 30, f"创建《{args.title}》")
    rc, so, se = _run_script("init_new_book.py", cli)
    if rc != 0:
        return fail(f"建书失败: {(se or so)[-500:]}")
    emit("init", 100, "骨架完成")
    return out({"ok": True, "book": args.title, "tail": (so or se)[-600:]})


# ---------------------------------------------------------------- 总纲流水线
def action_outline_state(book: str | None) -> int:
    """总纲阶段现状：有哪些候选、评审推荐哪版、是否已定稿。只读。"""
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op
    return out({"ok": True, **op.inspect_outline(name)})


def action_outline_new(book: str | None, idea: str, bench: str) -> int:
    """出三版总纲 + 评审。长任务：会真调模型，几分钟。"""
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op

    emit("research", 5, "联网调研同类题材")
    say(f"《{name}》总纲流水线开始")
    try:
        op.step_new(name, idea, bench)
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("outline", None, "失败")
        return fail(f"总纲生成失败: {type(e).__name__}: {e}")
    emit("outline", 100, "三版候选与评审已就绪")
    return out({"ok": True, "book": name, **op.inspect_outline(name)})


def action_outline_pick(book: str | None, cand: str, chapters: int) -> int:
    """人工裁决某一版 → 出定稿 + 卷纲 + 回填规则。长任务。"""
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op

    emit("pick", 10, f"采用候选{cand}")
    say(f"《{name}》采用候选{cand}，生成卷纲并回填规则")
    try:
        op.step_pick(name, cand, chapters)
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("pick", None, "失败")
        return fail(f"裁决失败: {type(e).__name__}: {e}")
    emit("pick", 100, "定稿与卷纲完成")
    return out({"ok": True, "book": name, "cand": cand,
                **op.inspect_outline(name)})


def action_read_outline(book: str | None, name_kind: str, cand: str) -> int:
    """读某个总纲文本（候选A/B/C、评审报告、定稿、卷纲）供界面弹窗显示。"""
    import book_context as bc
    name = book or bc.active_book()
    odir = bc.outline_dir(name)
    mapping = {
        "report": "总纲_评审报告.md",
        "final": "总纲_定稿.md",
        "volume": "卷一_卷纲_前10章.md",
        "research": "调研笔记.md",
    }
    if name_kind == "cand":
        if cand not in ("A", "B", "C"):
            return fail("cand 必须是 A/B/C")
        fname = f"总纲_候选{cand}.md"
    else:
        fname = mapping.get(name_kind, "")
    if not fname:
        return fail(f"未知类型: {name_kind}")
    p = odir / fname
    if not p.exists():
        return fail(f"文件不存在: {fname}")
    text = p.read_text(encoding="utf-8")
    return out({"ok": True, "kind": name_kind, "cand": cand,
                "file": fname, "text": text,
                "chineseChars": len(re.findall(r"[\u4e00-\u9fff]", text))})


# ---------------------------------------------------- 中断残件体检与清理
def action_health(book: str | None) -> int:
    """体检：中断留下的残件、空文件、可疑短文件。

    取消任务 = SIGKILL，进程来不及清理，所以要有地方把这些后果暴露出来。
    这个动作只读，不改任何东西。
    """
    import book_context as bc
    import safe_io
    name = book or bc.active_book()

    report = {}
    for label, d in (("outline", bc.outline_dir(name)),
                     ("chapters", bc.chapters_dir(name)),
                     ("archive", bc.archive_dir(name))):
        report[label] = safe_io.audit_dir(d, patterns=["*.md"])

    # 关键 JSON 是否还能解析（截断会直接打崩检查器）
    broken = []
    for label, p in (("rules", bc.rules_path(name)),
                     ("meta", bc.meta_path(name))):
        if p.exists():
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                broken.append({"file": str(p), "error": str(e)[:120]})

    total_bad = (len(report["outline"]["empty"]) + len(report["outline"]["partials"])
                 + len(report["outline"]["suspicious"])
                 + len(report["chapters"]["empty"]) + len(report["chapters"]["partials"])
                 + len(report["archive"]["empty"]) + len(report["archive"]["partials"])
                 + len(broken))
    return out({"ok": True, "book": name, "clean": total_bad == 0,
                "byArea": report, "brokenJson": broken,
                "totalIssues": total_bad})


def action_clean_partials(book: str | None, also_empty: bool) -> int:
    """清理中断残件。默认只删 .part；also_empty=True 才删空文件。

    空文件通常是中断产物，但也可能是你手动创建还没写。所以分开控制，
    界面默认只清 .part。
    """
    import book_context as bc
    import safe_io
    name = book or bc.active_book()

    removed = {"partials": [], "empty": []}
    for d in (bc.outline_dir(name), bc.chapters_dir(name), bc.archive_dir(name)):
        removed["partials"] += safe_io.cleanup_partials(d)
        if also_empty:
            for p in safe_io.audit_dir(d, patterns=["*.md"])["empty"]:
                try:
                    Path(p).unlink()
                    removed["empty"].append(p)
                except OSError:
                    pass
    return out({"ok": True, "book": name,
                "removedPartials": len(removed["partials"]),
                "removedEmpty": len(removed["empty"]),
                "detail": removed})


# -------------------------------------------------------------------- CLI
def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="小说工坊 JSON 接口")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("ping", "books"):
        sub.add_parser(name)

    for name in ("status", "chapters", "rules"):
        p = sub.add_parser(name)
        p.add_argument("--book", default=None)

    for name in ("read", "outline", "write", "check", "pipeline"):
        p = sub.add_parser(name)
        p.add_argument("--book", default=None)
        p.add_argument("--chapter", "-c", type=int, required=True)

    p = sub.add_parser("init-book")
    p.add_argument("--title", required=True)
    p.add_argument("--genre", default="")
    p.add_argument("--protagonist", default="")
    p.add_argument("--idea", default="")
    p.add_argument("--bench", default="")

    # 总纲流水线
    p = sub.add_parser("outline-state")
    p.add_argument("--book", default=None)
    p = sub.add_parser("outline-new")
    p.add_argument("--book", default=None)
    p.add_argument("--idea", default="")
    p.add_argument("--bench", default="")
    p = sub.add_parser("outline-pick")
    p.add_argument("--book", default=None)
    p.add_argument("--cand", required=True)
    p.add_argument("--chapters", type=int, default=10)
    p = sub.add_parser("health")
    p.add_argument("--book", default=None)
    p = sub.add_parser("clean-partials")
    p.add_argument("--book", default=None)
    p.add_argument("--also-empty", action="store_true")
    p = sub.add_parser("read-outline")
    p.add_argument("--book", default=None)
    p.add_argument("--kind", default="report",
                   choices=["cand", "report", "final", "volume", "research"])
    p.add_argument("--cand", default="")

    args = ap.parse_args()
    try:
        if args.cmd == "ping":
            return action_ping()
        if args.cmd == "books":
            return action_books()
        if args.cmd == "status":
            return action_status(args.book)
        if args.cmd == "chapters":
            return action_chapters(args.book)
        if args.cmd == "rules":
            return action_rules(args.book)
        if args.cmd == "read":
            return action_read(args.book, args.chapter)
        if args.cmd == "outline":
            return action_outline(args.book, args.chapter)
        if args.cmd == "write":
            return action_write(args.book, args.chapter)
        if args.cmd == "check":
            return action_check(args.book, args.chapter)
        if args.cmd == "pipeline":
            return action_pipeline(args.book, args.chapter)
        if args.cmd == "init-book":
            return action_init_book(args)
        if args.cmd == "outline-state":
            return action_outline_state(args.book)
        if args.cmd == "outline-new":
            return action_outline_new(args.book, args.idea, args.bench)
        if args.cmd == "outline-pick":
            return action_outline_pick(args.book, args.cand, args.chapters)
        if args.cmd == "read-outline":
            return action_read_outline(args.book, args.kind, args.cand)
        if args.cmd == "health":
            return action_health(args.book)
        if args.cmd == "clean-partials":
            return action_clean_partials(args.book, args.also_empty)
        return fail(f"未知动作: {args.cmd}")
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        return fail(f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    sys.exit(main())
