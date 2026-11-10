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


def action_model_config_get() -> int:
    """读模型/降级链配置的安全视图（无密钥）。"""
    sys.path.insert(0, str(TOOL_DIR))
    try:
        import model_config_api as mca
        return out(mca.read_config())
    except Exception as e:
        return fail(f"读取模型配置失败: {type(e).__name__}: {e}")


def action_model_config_set(chains: dict) -> int:
    """写各 agent 的降级链（只改 chain，不动密钥/provider）。"""
    sys.path.insert(0, str(TOOL_DIR))
    try:
        import model_config_api as mca
        r = mca.write_chains(chains or {})
        if not r.get("ok"):
            return fail(r.get("error", "写入失败"))
        return out(r)
    except Exception as e:
        return fail(f"写入模型配置失败: {type(e).__name__}: {e}")


def action_list_world_books() -> int:
    """列出可作为 WorldBook 导入的候选 md（供界面下拉选择，只读）。

    扫描工作区 `_协作/` 下的 .md（调研/作家产出），排除说明/共享/模板类，
    返回相对 repo 根的路径 —— 正好是 create-from-worldbook / import-world-book
    的 --file 参数格式（如 ../_协作/调研/交接给作家/驿路残影_WorldBook.md）。
    """
    base = HERMES_ROOT.parent / "_协作"      # repo/ 上一层的工作区根
    skip_names = {"README.md", "当前状态.md", "决策记录.md", "_template.md", ".gitkeep"}
    # 只把「世界观母本」列为候选：文件名带 WorldBook/世界观/设定，且落在
    # 调研/交接给作家 或 作家/创意与设定 这类产出目录；启动卡/说明文档排除。
    wb_kw = ("worldbook", "世界观", "设定", "world_bible", "worldbible")
    items = []
    if base.is_dir():
        for p in sorted(base.rglob("*.md")):
            low = p.name.lower()
            if p.name in skip_names or "共享" in p.parts:
                continue
            if not any(k in low for k in wb_kw):
                continue
            if "交接给作家" not in p.parts and "创意与设定" not in p.parts and "交接给插件" not in p.parts:
                continue
            rel = "../" + str(p.relative_to(HERMES_ROOT.parent)).replace("\\", "/")
            items.append({
                "file": rel,
                "name": p.name,
                "dir": str(p.parent.relative_to(base)).replace("\\", "/"),
                "chars": len(p.read_text(encoding="utf-8", errors="replace")),
            })
    return out({"ok": True, "worldBooks": items})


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


def action_set_style(book: str | None, preset: str) -> int:
    """设置本书的章节参数（字数区间 / 每章爽点数 / 调性）。

    power-fantasy（番茄爽文）：2500-3000 字，每章至少 1 个爽点
    tragedy（悲剧/历史向）：3000-4000 字，不要求爽点
    suspense（悬疑）：3000-3500 字，每章 1 个钩子
    """
    import book_settings as bs
    import book_context as bc
    name = book or bc.active_book()
    try:
        s = bs.apply_preset(name, preset)
    except Exception as e:
        return fail(f"设置风格失败: {type(e).__name__}: {e}")

    # 同时生成/刷新题材写作约束文件（2026-11-11）：
    # 让 prompt 里的题材禁令来自这本书的配置，而不是代码里写死。
    rules_written = None
    try:
        import book_rules as br
        p = br.ensure_template(name, preset)
        rules_written = str(p)
        say(f"题材约束已就位：{p.name}（可手改，改完即生效，不用改代码）")
    except Exception as e:
        say(f"生成题材约束失败（不影响设置）: {e}")

    say(f"《{name}》风格已设为 {preset}：{s['word_min']}-{s['word_max']} 字，"
        f"每章爽点 {s['payoff_per_chapter']} 个，调性 {s['tone']}")
    return out({"ok": True, "book": name, "preset": preset,
                "settings": s, "writingRules": rules_written})


def action_get_style(book: str | None) -> int:
    """查看本书的章节参数。"""
    import book_settings as bs
    import book_context as bc
    name = book or bc.active_book()
    return out({"ok": True, "book": name, "settings": bs.get_settings(name),
                "presets": list(bs.STYLE_PRESETS)})


def action_init_book(args) -> int:
    import book_context as bc
    cli = ["--title", args.title, "--genre", args.genre,
           "--protagonist", args.protagonist, "--idea", args.idea]
    if args.bench:
        cli += ["--bench", args.bench]
    # 设定问卷：只有真的填了才传，没填就完全走老路径（AI 自由发挥）
    settings_raw = getattr(args, "settings", "") or ""
    if settings_raw.strip():
        cli += ["--settings", settings_raw]
    emit("init", 30, f"创建《{args.title}》")
    rc, so, se = _run_script("init_new_book.py", cli)
    if rc != 0:
        return fail(f"建书失败: {(se or so)[-500:]}")
    emit("init", 100, "骨架完成")

    # 风格预设（2026-11-10）：建完书立刻套，这样后面生成的总纲/正文
    # 一上来就是对的字数和爽点密度，不用事后补。
    preset = (getattr(args, "style_preset", "") or "").strip()
    style_info = None
    if preset:
        try:
            import book_settings as bs
            style_info = bs.apply_preset(args.title, preset)
            say(f"已套用风格预设 {preset}：{style_info['word_min']}-"
                f"{style_info['word_max']} 字，每章爽点 "
                f"{style_info['payoff_per_chapter']} 个")
            # 生成题材写作约束文件（prompt 里的题材禁令从这里读）
            try:
                import book_rules as br
                rp = br.ensure_template(args.title, preset)
                say(f"题材约束已生成：{rp.name}（可手改）")
            except Exception as _re:
                say(f"题材约束生成失败（不影响建书）: {_re}")
        except Exception as e:
            say(f"套用风格预设失败（不影响建书）: {e}")
    else:
        # 没选预设也要给一份默认模板，避免以后 prompt 里题材段是空的
        try:
            import book_rules as br
            br.ensure_template(args.title, "tragedy")
        except Exception:
            pass

    return out({"ok": True, "book": args.title,
                "style": style_info, "tail": (so or se)[-600:]})


# ---------------------------------------------------- 世界状态：实体 + 关系图谱
def _parse_attrs(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def action_world(book: str | None) -> int:
    """一次查完：实体、关系、伏笔关联。

    给插件画关系图用。只读两张表，不碰向量库（快，无需加载 BGE）。

    返回的 graph 已经是「节点 + 边」形式，前端不用再拼：
      nodes: [{id, code, name, kind, type, first, last, attrs}]
      edges: [{id, code, from, to, relation, chapter}]
    未在 entities 里登记的名字会作为「幽灵节点」出现（degree 低、纯文字），
    这样关系图不会因为缺条目而丢边。
    """
    import book_context as bc
    name = book or bc.active_book()
    tp = bc.tracking_db_path(name)
    if not tp.exists():
        return out({"ok": True, "book": name, "nodes": [], "edges": [],
                    "foreshadows": [], "note": "该书还没有追踪库"})

    conn = sqlite3.connect(tp)
    conn.row_factory = sqlite3.Row
    try:
        ents = conn.execute(
            "SELECT code, kind, name, type, first_chapter, last_chapter, "
            "status, attributes FROM entities").fetchall()
        rels = conn.execute(
            "SELECT code, from_name, to_name, relation, first_chapter, updated_chapter "
            "FROM relationships").fetchall()
        fss = conn.execute(
            "SELECT code, content, type, status, planted_chapter, mentioned, "
            "resolved_chapter, related FROM foreshadows").fetchall()
    except sqlite3.OperationalError as e:
        return fail(f"追踪库结构异常: {e}")
    finally:
        conn.close()

    nodes = []
    by_name = {}
    for r in ents:
        node = {
            "id": r["code"] or r["name"],
            "code": r["code"] or "",
            "name": r["name"],
            "kind": r["kind"] or "character",
            "type": r["type"] or "",
            "first": r["first_chapter"] or 0,
            "last": r["last_chapter"] or 0,
            "status": r["status"] or "active",
            "attrs": _parse_attrs(r["attributes"]),
            "ghost": False,
        }
        nodes.append(node)
        by_name[node["name"]] = node

    edges = []
    for r in rels:
        a, b = r["from_name"], r["to_name"]
        # 关系两端若没登记成实体，补一个幽灵节点，避免边悬空
        for who in (a, b):
            if who and who not in by_name:
                ghost = {
                    "id": f"ghost:{who}", "code": "", "name": who,
                    "kind": "unknown", "type": "", "first": 0, "last": 0,
                    "status": "active", "attrs": {}, "ghost": True,
                }
                nodes.append(ghost)
                by_name[who] = ghost
        if not a or not b:
            continue
        edges.append({
            "id": r["code"] or f"{a}->{b}",
            "code": r["code"] or "",
            "from": a,
            "to": b,
            "relation": r["relation"] or "",
            "chapter": r["updated_chapter"] or r["first_chapter"] or 0,
        })

    # 度数：谁的线最多，图里就画大一点
    degree = {}
    for e in edges:
        degree[e["from"]] = degree.get(e["from"], 0) + 1
        degree[e["to"]] = degree.get(e["to"], 0) + 1
    for n in nodes:
        n["degree"] = degree.get(n["name"], 0)

    # 事实库里有、但实体表没登记的角色 → 补幽灵节点
    #
    # 实测「锈」在 facts 里有 3 条（镜中人，核心角色），但 entities 表里没有，
    # 于是图谱上完全看不到他——图缺了最重要的配角之一。这不是显示问题，
    # 是「AI 提取到了事实但没登记成实体」，属于要修的缺口。补成幽灵节点
    # 让它在图上可见（虚线空心），并在实体编辑里可以正式登记。
    fp = bc.facts_db_path(name)
    if fp.exists():
        fconn = None
        try:
            fconn = sqlite3.connect(fp)
            orphans = fconn.execute(
                "SELECT entity_name, entity_type, COUNT(*) n FROM facts "
                "WHERE is_current=1 AND entity_type='character' "
                "GROUP BY entity_name ORDER BY n DESC").fetchall()
            for oname, otype, cnt in orphans:
                if not oname or oname in by_name:
                    continue
                ghost = {
                    "id": f"ghost:{oname}", "code": "", "name": oname,
                    "kind": "character", "type": "",
                    "first": 0, "last": 0, "status": "active",
                    "attrs": {}, "ghost": True, "orphan": True,
                    "factCount": cnt,
                }
                nodes.append(ghost)
                by_name[oname] = ghost
        except sqlite3.OperationalError:
            pass
        finally:
            if fconn is not None:
                fconn.close()

    for n in nodes:
        n.setdefault("degree", degree.get(n["name"], 0))

    fs_list = []
    for r in fss:
        related = r["related"]
        try:
            rel = json.loads(related) if related else []
        except (json.JSONDecodeError, TypeError):
            rel = []
        if isinstance(rel, str):
            rel = [rel]
        fs_list.append({
            "id": r["code"] or "",
            "content": r["content"] or "",
            "type": r["type"] or "",
            "status": r["status"] or "",
            "planted": r["planted_chapter"] or 0,
            "mentioned": r["mentioned"] or "",
            "resolved": r["resolved_chapter"] or 0,
            "related": rel if isinstance(rel, list) else [],
        })

    return out({"ok": True, "book": name, "nodes": nodes, "edges": edges,
                "foreshadows": fs_list})


def action_entity(book: str | None, code: str, name_q: str) -> int:
    """单个实体详情：属性、参与的关系、相关伏笔、事实库里的记录。

    事实库那段要 sqlite 直接查，不初始化 MemoryAPI（避免加载 BGE 模型）。
    """
    import book_context as bc
    name = book or bc.active_book()
    tp = bc.tracking_db_path(name)
    if not tp.exists():
        return fail("该书还没有追踪库")

    conn = sqlite3.connect(tp)
    conn.row_factory = sqlite3.Row
    try:
        if code:
            row = conn.execute(
                "SELECT * FROM entities WHERE code = ?", (code,)).fetchone()
        elif name_q:
            row = conn.execute(
                "SELECT * FROM entities WHERE name = ?", (name_q,)).fetchone()
        else:
            return fail("需要 code 或 name")
        if row is None:
            return fail(f"找不到实体 {code or name_q}")

        entity = {
            "code": row["code"] or "",
            "name": row["name"],
            "kind": row["kind"] or "",
            "type": row["type"] or "",
            "first": row["first_chapter"] or 0,
            "last": row["last_chapter"] or 0,
            "status": row["status"] or "",
            "attrs": _parse_attrs(row["attributes"]),
            "description": row["description"] or "",
        }

        rels = conn.execute(
            "SELECT code, from_name, to_name, relation, first_chapter, updated_chapter "
            "FROM relationships WHERE from_name = ? OR to_name = ?",
            (entity["name"], entity["name"])).fetchall()
        entity["relations"] = [
            {"code": r["code"] or "", "from": r["from_name"], "to": r["to_name"],
             "relation": r["relation"] or "",
             "chapter": r["updated_chapter"] or r["first_chapter"] or 0}
            for r in rels
        ]

        # 相关伏笔：related 里提到该角色，或正文里出现其名字
        fs_rows = conn.execute(
            "SELECT code, content, status, planted_chapter, related FROM foreshadows"
        ).fetchall()
    finally:
        conn.close()

    hits = []
    for r in fs_rows:
        rel = r["related"] or ""
        content = r["content"] or ""
        if entity["name"] in rel or entity["name"] in content:
            hits.append({"id": r["code"] or "", "content": content,
                         "status": r["status"] or "",
                         "planted": r["planted_chapter"] or 0})
    entity["foreshadows"] = hits

    # 事实库（只读 sqlite，不加载 BGE）
    #
    # 返回里把「现行」和「历史」分开：
    #   current — is_current=1，界面上正文显示这些
    #   history — is_current=0，被改掉/删掉的旧值，折叠区里可看演变
    # 原来混在一起返回，界面会把已删的事实也列出来，看起来像「删了没生效」。
    facts, history = [], []
    fp = bc.facts_db_path(name)
    if fp.exists():
        fconn = sqlite3.connect(fp)
        fconn.row_factory = sqlite3.Row
        try:
            for r in fconn.execute(
                "SELECT attribute, value, chapter, is_current, fact_category "
                "FROM facts WHERE entity_name = ? ORDER BY is_current DESC, chapter DESC",
                (entity["name"],)):
                item = {
                    "attribute": r["attribute"] or "",
                    "value": r["value"] or "",
                    "chapter": r["chapter"] or 0,
                    "current": bool(r["is_current"]),
                    "category": r["fact_category"] or "subplot",
                }
                (facts if item["current"] else history).append(item)
        except sqlite3.OperationalError:
            pass
        finally:
            fconn.close()
    entity["facts"] = facts
    entity["history"] = history

    return out({"ok": True, "book": name, "entity": entity})


def action_facts(book: str | None, entity: str, limit: int) -> int:
    """事实库浏览：分组、搜索、筛选。

    返回的数据是「按实体分组」的，因为界面上你查的是「某个角色有哪些设定」，
    不是「库里第 37 条是什么」。同时给分类统计，便于做筛选器。

    Args:
        entity: 只看某个实体（精确名）
        limit: 最多返回多少条
    """
    import book_context as bc
    name = book or bc.active_book()
    fp = bc.facts_db_path(name)
    if not fp.exists():
        return out({"ok": True, "book": name, "groups": [], "total": 0,
                    "entities": [], "categories": {}, "entityTypes": {}})

    conn = sqlite3.connect(fp)
    conn.row_factory = sqlite3.Row
    try:
        where = "WHERE is_current = 1"
        params: list = []
        if entity:
            where += " AND entity_name = ?"
            params.append(entity)
        rows = conn.execute(
            f"SELECT entity_type, entity_name, attribute, value, chapter, "
            f"fact_category FROM facts {where} "
            f"ORDER BY entity_name, attribute LIMIT ?", (*params, limit)).fetchall()

        ents = [r[0] for r in conn.execute(
            "SELECT DISTINCT entity_name FROM facts WHERE is_current=1 "
            "ORDER BY entity_name")]
        total = conn.execute(
            "SELECT COUNT(*) FROM facts WHERE is_current=1").fetchone()[0]
        cats = {r[0] or "subplot": r[1] for r in conn.execute(
            "SELECT fact_category, COUNT(*) FROM facts WHERE is_current=1 "
            "GROUP BY fact_category")}
        types = {r[0] or "other": r[1] for r in conn.execute(
            "SELECT entity_type, COUNT(*) FROM facts WHERE is_current=1 "
            "GROUP BY entity_type")}
    finally:
        conn.close()

    # 按实体分组：同一实体的多条事实聚在一起
    #
    # 2026-11 修复：同一实体在 facts 表里可能有多条不同 entity_type 的记录
    # （实测「林渊」同时是 character / event / relationship）。原来按
    # (entity_name, entity_type) 分组，同一角色会被拆成好几组，且组上标的
    # 类型取决于哪条先读到——界面按「人物」筛选时会漏掉主角。
    # 现在：实体只归一组，类型按优先级取（character > location > item >
    # relationship > event），因为「林渊是人物」比「林渊有条事件记录」更能
    # 代表这个实体是什么。
    TYPE_PRIORITY = {
        "character": 0, "location": 1, "item": 2,
        "relationship": 3, "event": 4,
    }
    groups: dict = {}
    for r in rows:
        key = r["entity_name"] or "(未知)"
        etype = r["entity_type"] or "other"
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "entity": key,
                "entityType": etype,
                "types": [],
                "facts": [],
            }
        if etype not in g["types"]:
            g["types"].append(etype)
        # 取优先级最高的类型作为该实体的主类型
        cur = TYPE_PRIORITY.get(g["entityType"], 9)
        new = TYPE_PRIORITY.get(etype, 9)
        if new < cur:
            g["entityType"] = etype
        g["facts"].append({
            "attribute": r["attribute"] or "",
            "value": r["value"] or "",
            "chapter": r["chapter"] or 0,
            "category": r["fact_category"] or "subplot",
            "entityType": etype,
        })

    # appears_in 这类「章节占位」事实：保留但标出来，界面可隐藏
    for g in groups.values():
        g["placeholderOnly"] = all(
            f["attribute"] == "appears_in" for f in g["facts"])

    ordered = sorted(groups.values(), key=lambda g: (-len(g["facts"]), g["entity"]))
    return out({
        "ok": True, "book": name, "total": total,
        "entities": ents, "categories": cats, "entityTypes": types,
        "groups": ordered,
    })


# ---------------------------------------------------- 编辑：改前快照 + 复原
def _edit_ctx(book: str | None):
    """编辑用的上下文：书名 + 书根目录 + tracking 路径 + 确保库存在。

    注意：只给「写操作」用。只读操作（snapshots/restore 的列举）不要调它，
    否则一次查看就会给新书凭空建库。
    """
    import book_context as bc
    import edit_ops
    name = book or bc.active_book()
    root = bc.book_root(name)
    fp = bc.facts_db_path(name)
    tp = bc.tracking_db_path(name)
    # 新书没有 db：编辑前先建好，否则「新建书→马上加关系」直接报错
    edit_ops.ensure_dbs(fp, tp, name)
    return name, root, tp


def _read_ctx(book: str | None):
    """只读上下文：不建库。"""
    import book_context as bc
    name = book or bc.active_book()
    return name, bc.book_root(name), bc.tracking_db_path(name)


def _ensure_snapshot(name: str, book_root, tp, reason: str):
    """改前快照。失败不阻塞编辑（宁可改成功但没备份，也不要改不了），
    但会在返回里标明 snapshot=False，界面据此提示风险。"""
    import edit_snapshots
    try:
        dest = edit_snapshots.take_snapshot(book_root, [tp], reason=reason)
        return dest.name if dest else None
    except Exception as e:
        say(f"快照失败（编辑继续）: {e}")
        return None


def action_edit_fact(args) -> int:
    """改/增/删一条事实。"""
    import edit_ops
    import book_context as bc
    name, root, _tp = _edit_ctx(args.book)
    fp = bc.facts_db_path(name)

    snap = _ensure_snapshot(name, root, _tp, f"fact:{args.op}:{args.entity}")
    if args.op == "update":
        r = edit_ops.update_fact(fp, args.entity, args.attribute,
                                 args.value, args.chapter)
    elif args.op == "add":
        r = edit_ops.add_fact(fp, args.entity, args.entity_type or "character",
                              args.attribute, args.value, args.chapter,
                              args.category or "subplot")
    elif args.op == "delete":
        r = edit_ops.delete_fact(fp, args.entity, args.attribute)
    else:
        return fail(f"未知 op: {args.op}")
    return out({"ok": True, "op": args.op, "snapshot": snap, "result": r})


def action_edit_entity(args) -> int:
    """改实体 / 把幽灵节点正式登记。"""
    import edit_ops
    name, root, tp = _edit_ctx(args.book)

    if args.op == "register":
        snap = _ensure_snapshot(name, root, tp, f"register:{args.name}")
        attrs = json.loads(args.attributes) if args.attributes else {}
        r = edit_ops.register_orphan(tp, args.name, args.kind or "character",
                                     args.entity_type or "", attrs,
                                     args.chapter, book=name)
        return out({"ok": True, "op": "register", "snapshot": snap, "result": r})

    if args.op == "update":
        snap = _ensure_snapshot(name, root, tp, f"entity:update:{args.code or args.name}")
        patch = json.loads(args.patch) if args.patch else {}
        r = edit_ops.update_entity(tp, args.code, args.name, patch)
        return out({"ok": True, "op": "update", "snapshot": snap, "result": r})

    return fail(f"未知 op: {args.op}")


def action_edit_relation(args) -> int:
    import edit_ops
    name, root, tp = _edit_ctx(args.book)
    if args.op == "delete":
        snap = _ensure_snapshot(name, root, tp, f"relation:delete:{args.code}")
        return out({"ok": True, "op": "delete", "snapshot": snap,
                    "result": edit_ops.delete_relation(tp, args.code)})
    snap = _ensure_snapshot(
        name, root, tp, f"relation:{args.from_name}->{args.to_name}")
    r = edit_ops.upsert_relation(tp, args.from_name, args.to_name,
                                 args.relation, args.chapter)
    return out({"ok": True, "op": "upsert", "snapshot": snap, "result": r})


def action_edit_foreshadow(args) -> int:
    import edit_ops
    name, root, tp = _edit_ctx(args.book)
    snap = _ensure_snapshot(name, root, tp, f"foreshadow:{args.code}")
    patch = json.loads(args.patch) if args.patch else {}
    return out({"ok": True, "snapshot": snap,
                "result": edit_ops.update_foreshadow(tp, args.code, patch)})


# ---------------------------------------------------- 快照列表 / 复原
def action_snapshots(book: str | None) -> int:
    import edit_snapshots
    name, root, _tp = _read_ctx(book)   # 只读，不建库
    return out({"ok": True, "book": name,
                "snapshots": edit_snapshots.list_snapshots(root)})


def action_restore(book: str | None, stamp: str) -> int:
    import edit_snapshots
    name, root, tp = _read_ctx(book)    # 恢复不该改动库结构
    r = edit_snapshots.restore_snapshot(root, stamp, [tp])
    return out({"ok": True, "book": name, "restore": r})


# ---------------------------------------------------- 工坊 v2：导演台 / 游戏化
#
# 三件套（队伍栏 / 任务日志 / 导演台）共用的数据层是 state_events 表，
# 与 entities/foreshadows 同库（追踪库）。这里只做 JSON 封装，判断全在
# state_events.py —— 命令行与插件共用一份实现，不重算。
def action_game_state(book: str | None, chapter: int) -> int:
    """队伍栏 + 任务日志 + 导演台 的一次性数据源。

    返回：
      nodes/edges/foreshadows —— 复用 action_world 的既有数据（前端一份就够）
      plans                   —— 本章排片（含对账状态）
      summary                 —— 本章 排片/已落实/待落实
      kinds                   —— kind 中文标签表（前端不必硬编码）
    """
    import book_context as bc
    import state_events as se
    name = book or bc.active_book()
    # 世界数据：直接调同文件里的函数，但它是 out() 会 print —— 改成内联读取
    tp = bc.tracking_db_path(name)
    nodes, edges, fs_list = [], [], []
    if tp.exists():
        conn = sqlite3.connect(tp)
        conn.row_factory = sqlite3.Row
        try:
            for r in conn.execute(
                    "SELECT code, kind, name, type, first_chapter, last_chapter, "
                    "status, owner, description, attributes FROM entities"):
                nodes.append({
                    "id": r["code"] or r["name"], "code": r["code"] or "",
                    "name": r["name"], "kind": r["kind"] or "character",
                    "type": r["type"] or "", "first": r["first_chapter"] or 0,
                    "last": r["last_chapter"] or 0, "status": r["status"] or "active",
                    "owner": r["owner"] or "", "description": r["description"] or "",
                    "attrs": _parse_attrs(r["attributes"]),
                })
            for r in conn.execute(
                    "SELECT code, from_name, to_name, relation, first_chapter, "
                    "updated_chapter FROM relationships"):
                edges.append({
                    "id": r["code"] or f"{r['from_name']}->{r['to_name']}",
                    "code": r["code"] or "", "from": r["from_name"],
                    "to": r["to_name"], "relation": r["relation"] or "",
                    "chapter": r["updated_chapter"] or r["first_chapter"] or 0,
                })
            for r in conn.execute(
                    "SELECT code, content, type, status, planted_chapter, mentioned, "
                    "resolved_chapter, related, revealed_to_reader, known_by "
                    "FROM foreshadows"):
                try:
                    rel = json.loads(r["related"]) if r["related"] else []
                except (json.JSONDecodeError, TypeError):
                    rel = []
                if isinstance(rel, str):
                    rel = [rel]
                try:
                    known = json.loads(r["known_by"]) if r["known_by"] else []
                except (json.JSONDecodeError, TypeError):
                    known = []
                fs_list.append({
                    "id": r["code"] or "", "content": r["content"] or "",
                    "type": r["type"] or "", "status": r["status"] or "active",
                    "planted": r["planted_chapter"] or 0,
                    "mentioned": r["mentioned"] or "",
                    "resolved": r["resolved_chapter"] or 0,
                    "related": rel if isinstance(rel, list) else [],
                    "revealedToReader": bool(r["revealed_to_reader"]),
                    "knownBy": known if isinstance(known, list) else [],
                })
        except sqlite3.OperationalError:
            pass  # 新库可能还没 foreshadows 扩展列
        finally:
            conn.close()

    # 事实库里有、实体表没登记的角色 → 补幽灵节点（沿用 action_world 的做法）。
    # 实测「锈」在 facts 有 3 条但 entities 没有；不补的话队伍栏会丢掉这个
    # 核心配角。gameState 是界面唯一数据源，必须自带，别让前端再拼一次。
    fp = bc.facts_db_path(name)
    if fp.exists():
        known = {n["name"] for n in nodes}
        fconn = None
        try:
            fconn = sqlite3.connect(fp)
            for oname, cnt in fconn.execute(
                    "SELECT entity_name, COUNT(*) n FROM facts "
                    "WHERE is_current=1 AND entity_type='character' "
                    "GROUP BY entity_name ORDER BY n DESC"):
                if oname and oname not in known:
                    nodes.append({
                        "id": f"ghost:{oname}", "code": "", "name": oname,
                        "kind": "character", "type": "", "first": 0, "last": 0,
                        "status": "active", "owner": "", "description": "",
                        "attrs": {}, "ghost": True, "factCount": cnt,
                    })
                    known.add(oname)
        except sqlite3.OperationalError:
            pass
        finally:
            if fconn is not None:
                fconn.close()

    # 过期判定：埋入超 50 章未回收
    latest = bc.latest_chapter(name)
    for f in fs_list:
        last = f["planted"] or 0
        raw = f["mentioned"]
        if isinstance(raw, int):
            last = max(last, raw)
        elif raw:
            for tok in str(raw).replace("，", ",").split(","):
                if tok.strip().isdigit():
                    last = max(last, int(tok.strip()))
        f["gapChapters"] = max(0, latest - last)
        f["expired"] = (f["status"] in ("active", "mentioned")
                        and f["gapChapters"] >= 50)
    plans = se.list_events(name, chapter=chapter, source="planned")
    return out({
        "ok": True, "book": name, "chapter": chapter,
        "nodes": nodes, "edges": edges, "foreshadows": fs_list,
        "plans": plans, "summary": se.plans_summary(name, chapter),
        "kinds": se.KIND_LABELS,
    })


def action_plan_add(args) -> int:
    import book_context as bc
    import state_events as se
    name = args.book or bc.active_book()
    try:
        row = se.add_plan(name, args.chapter, args.kind, args.detail,
                          entity_name=args.entity or "", entity_code=args.code or "",
                          check_words=args.check_words or "")
    except (ValueError, RuntimeError) as e:
        return fail(str(e))
    return out({"ok": True, "plan": row,
                "summary": se.plans_summary(name, args.chapter)})


def action_plan_delete(args) -> int:
    import book_context as bc
    import state_events as se
    name = args.book or bc.active_book()
    ok = se.delete_plan(name, args.id)
    return out({"ok": ok, "summary": se.plans_summary(name, args.chapter)})


def action_plan_set_applied(args) -> int:
    import book_context as bc
    import state_events as se
    name = args.book or bc.active_book()
    ok = se.set_applied(name, args.id, bool(args.applied))
    return out({"ok": ok, "summary": se.plans_summary(name, args.chapter)})


def action_plan_reconcile(book: str | None, chapter: int) -> int:
    import book_context as bc
    import state_events as se
    name = book or bc.active_book()
    r = se.reconcile_chapter(name, chapter)
    # transport 层 ok 必须恒为 True：service.js 的 _call 把 ok:false 当异常抛，
    # 而「本章还没写正文」是**正常的业务结果**（排的是未来的章），不该变成
    # 前端 catch 里的报错。真实对账状态放 checked，失败原因放 error。
    r["checked"] = bool(r.get("ok"))
    r["ok"] = True
    return out(r)


def action_plan_timeline(book: str | None, entity: str) -> int:
    """角色详情「事件时间线」：该实体的 state_events + 事实库章节记录。"""
    import book_context as bc
    import state_events as se
    name = book or bc.active_book()
    events = se.timeline_for_entity(name, entity)
    return out({"ok": True, "book": name, "entity": entity, "events": events})


# ---------------------------------------------------- 书管理：切换 / 删除
def action_switch_book(name: str) -> int:
    """真正切换活动书（改 active_book.json，影响命令行与所有脚本）。"""
    import book_context as bc
    if not name:
        return fail("需要书名")
    bc.set_active(name)
    return out({"ok": True, "active": bc.active_book()})


def action_delete_book(book: str | None, confirm_name: str,
                       purge: bool) -> int:
    """删除一本书。

    安全设计（删书是唯一不可用快照撤销的操作，因为快照存在书目录里）：
    1. 必须传 confirm_name 且与书名完全一致 —— 防止误点
    2. 默认 purge=False：移到 书库/_deleted/<书名>-<时间戳>/ 而不是真删，
       后悔了能从回收站搬回来
    3. purge=True 才真删（用户明确要求时）
    4. 同时清掉 tracking_db 里的同名 db
    5. 若删的是活动书，自动切到剩下的第一本
    """
    import book_context as bc
    import shutil
    name = book or ""
    if not name:
        return fail("需要书名")
    if confirm_name != name:
        return fail(f"确认名不匹配：要输入「{name}」")
    if not (bc.LIBRARY_DIR / name).is_dir():
        return fail(f"书库/{name} 不存在")

    root = bc.book_root(name)
    tp = bc.tracking_db_path(name)

    # 删之前先整库快照（万一 purge=False 也要留证据）
    try:
        import edit_snapshots
        edit_snapshots.take_snapshot(root, [tp], reason=f"删除 {name} 之前")
    except Exception as e:
        say(f"删前快照失败（继续）: {e}")

    moved_to = None
    if purge:
        shutil.rmtree(root, ignore_errors=True)
        if tp.exists():
            tp.unlink(missing_ok=True)
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        trash = bc.LIBRARY_DIR / "_deleted" / f"{name}-{stamp}"
        trash.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root), str(trash))
        if tp.exists():
            shutil.move(str(tp), str(trash / (name + ".db")))
        moved_to = str(trash)

    # 活动书被删了要换一本
    switched = None
    remaining = bc.list_books()
    try:
        cur = bc.active_book()
    except Exception:
        cur = ""
    if cur == name or not cur:
        if remaining:
            bc.set_active(remaining[0])
            switched = remaining[0]
        else:
            # 全删光了：清掉登记表
            try:
                bc.REGISTRY_PATH.unlink(missing_ok=True)
            except OSError:
                pass

    return out({"ok": True, "deleted": name, "purged": purge,
                "movedTo": moved_to, "switchedTo": switched,
                "remaining": remaining})


# ---------------------------------------------------------------- 日志
def action_job_log(job_id: str, since: int, book: str | None) -> int:
    """读某次任务的完整日志。

    JobRunner 在 Host 内存里存日志，但重启就没了。这里同时读磁盘上的
    持久化副本：每本书 .logs/<jobId>.log 保存完整输出，
    所以「跑完重启后还能查历史」。
    """
    import book_context as bc
    name = book or bc.active_book()
    log_dir = bc.book_root(name) / ".logs"
    p = log_dir / f"{job_id}.log"
    if not p.exists():
        return out({"ok": True, "found": False, "lines": [], "total": 0})
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return fail(f"读日志失败: {e}")
    lines = text.splitlines()
    start = max(0, int(since or 0))
    return out({"ok": True, "found": True, "file": str(p),
                "lines": lines[start:], "total": len(lines),
                "cursor": len(lines)})


def action_logs_index(book: str | None) -> int:
    """列出该书所有历史运行日志（按时间倒序）。"""
    import book_context as bc
    name = book or bc.active_book()
    log_dir = bc.book_root(name) / ".logs"
    if not log_dir.is_dir():
        return out({"ok": True, "book": name, "logs": []})
    items = []
    for p in sorted(log_dir.glob("*.log"), key=lambda x: x.stat().st_mtime,
                    reverse=True):
        st = p.stat()
        items.append({
            "jobId": p.stem,
            "name": p.name,
            "bytes": st.st_size,
            "lines": sum(1 for _ in p.open(encoding="utf-8", errors="replace")),
            "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        })
    return out({"ok": True, "book": name, "logs": items[:60]})


# ---------------------------------------------------------------- 总纲流水线
def action_outline_state(book: str | None) -> int:
    """总纲阶段现状：有哪些候选、评审推荐哪版、是否已定稿。只读。"""
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op
    return out({"ok": True, **op.inspect_outline(name)})


def action_outline_new(book: str | None, idea: str, bench: str,
                       regen: bool = False) -> int:
    """出三版总纲 + 评审。长任务：会真调模型，几分钟。

    regen=True：先清掉旧候选/定稿/卷纲再重跑（换世界观或换方向时用）。
    不清的话 step_new 的幂等逻辑会把已存在的候选全部跳过，等于什么都没发生。
    """
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op

    if regen:
        odir = bc.outline_dir(name)
        removed = []
        for fname in ("总纲_候选A.md", "总纲_候选B.md", "总纲_候选C.md",
                      "总纲_评审报告.md"):
            p = odir / fname
            if p.exists():
                p.unlink(missing_ok=True)
                removed.append(fname)

        # 旧定稿归档（重命名而非删除）：既保留可对比，又不会挡住新候选。
        # 2026-11-10：之前 regen 保留定稿，而插件看到 hasFinal=true 就渲染
        # 「已定稿」视图，新候选被挡掉 → 用户以为"没生成/没让我选"。
        # 归档后 inspect_outline 的 pendingPick 会正确为 true，界面显示选择卡。
        old_final = odir / "总纲_定稿.md"
        archived = None
        if old_final.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            archived = odir / f"总纲_定稿_旧版_{stamp}.md"
            try:
                old_final.rename(archived)
            except OSError as e:
                say(f"旧定稿归档失败（继续）: {e}")
                archived = None

        msg = f"重新生成：已清 {len(removed)} 个旧文件"
        if archived:
            msg += f"，旧定稿已归档为 {archived.name}"
        else:
            msg += "，定稿/卷纲保留"
        say(msg)

    emit("research", 5, "联网调研同类题材")
    say(f"《{name}》总纲流水线开始")
    try:
        op.step_new(name, idea, bench,
                    on_progress=lambda pct, msg: emit('outline', pct, msg))
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("outline", None, "失败")
        return fail(f"总纲生成失败: {type(e).__name__}: {e}")
    emit("outline", 100, "三版候选与评审已就绪")
    return out({"ok": True, "book": name, **op.inspect_outline(name)})


def action_outline_pick(book: str | None, cand: str, chapters: int) -> int:
    """人工裁决某一版 → 出定稿 + 卷纲 + 回填规则。长任务。

    进度分三段上报，界面才能显示「正在写卷纲」而不是卡在 10%：
      5%  开始
      20% 总纲定稿写完
      60% 卷纲写完
      90% 规则回填完
      100% 全部完成
    """
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op

    emit("pick", 5, f"采用候选{cand}")
    say(f"《{name}》采用候选{cand}，生成卷纲并回填规则")
    try:
        # 分步调用而不是一次性 step_pick()，目的是在每一步前上报进度。
        # step_pick 内部也有同样的逻辑，这里用 op 的细粒度函数会更啰嗦；
        # 折中：调 step_pick 但通过回调打点。
        op.step_pick(name, cand, chapters, on_progress=lambda pct, msg: emit("pick", pct, msg))
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("pick", None, "失败")
        return fail(f"裁决失败: {type(e).__name__}: {e}")
    emit("pick", 100, "定稿与卷纲完成")
    return out({"ok": True, "book": name, "cand": cand,
                **op.inspect_outline(name)})


def action_create_from_worldbook(book: str | None, file: str, protagonist: str,
                                 genre: str, idea: str, bench: str,
                                 force: bool) -> int:
    """从 WorldBook 一步建书（世界观上游·第一输入）。

    用户给「书名 + WorldBook 路径」，系统建书 + 落 世界观设定.md + 抽题材/点子，
    不再「先填问卷建书 → 再导入」。长任务（含一次纯本地规范化，很快）。
    """
    import book_context as bc
    sys.path.insert(0, str(TOOL_DIR))
    import create_book_from_worldbook as cfw

    if not book:
        return fail("需要书名（--book）")
    p = Path(file)
    if not p.is_absolute():
        p = (HERMES_ROOT / p).resolve()
    emit("create", 20, f"从 WorldBook 建书：{p.name}")
    say(f"《{book}》从 WorldBook 一步建书（世界观上游）")
    try:
        r = cfw.create_from_worldbook(book, p, protagonist=protagonist,
                                      genre=genre, idea=idea, bench=bench,
                                      set_active=True, force=force)
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("create", None, "失败")
        return fail(f"建书失败: {type(e).__name__}: {e}")
    emit("create", 100, "书与世界观已就位")
    return out({"ok": True, **r})


def action_import_world_book(book: str | None, file: str, force: bool,
                             keep_raw: bool) -> int:
    """导入外部世界观母本（WorldBook md）→ 本书 世界观设定.md（方案 A 导入模式）。

    世界观是上游：导入后生成三版总纲时作为锁死约束注入；写正文时只读。
    """
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import import_world_book as iwb

    if not file:
        return fail("需要 --file 指定外部 md 路径")
    p = Path(file)
    if not p.is_absolute():
        # 相对路径按 repo 根解析（HERMES_ROOT = repo/；_协作/ 在 repo 上层）
        p = (HERMES_ROOT / p).resolve()
    emit("import", 20, f"导入世界观母本：{p.name}")
    say(f"《{name}》导入世界观母本 {p.name}")
    try:
        out_path = iwb.import_world_book(name, p, force=force, keep_raw=keep_raw)
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("import", None, "失败")
        return fail(f"导入失败: {type(e).__name__}: {e}")
    emit("import", 100, "世界观设定已导入")
    return out({"ok": True, "book": name, "file": str(out_path),
                "chars": len(safe_read(out_path))})


def safe_read(p) -> str:
    try:
        return Path(p).read_text(encoding="utf-8")
    except OSError:
        return ""


def action_world_bible(book: str | None, force: bool) -> int:
    """世界观阶段（生成模式·上游）：从 book.json 生成 世界观设定.md（长任务，调模型）。

    2026-11-10 方案 A：世界观是上游，**不再依赖总纲**。
    - 已有（导入模式或已生成）→ 默认跳过，不覆盖锁死设定；--force 才重写。
    - step_new 在生成三版总纲前会自动兜底调用它。
    """
    import book_context as bc
    name = book or bc.active_book()
    sys.path.insert(0, str(TOOL_DIR))
    import outline_pipeline as op

    emit("bible", 10, "生成世界观设定（worldbuilder 专职·上游）")
    say(f"《{name}》世界观阶段（生成模式）开始")
    try:
        p = op.step_world_bible(name, force=force,
                                on_progress=lambda pct, msg: emit("bible", pct, msg))
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit("bible", None, "失败")
        return fail(f"世界观设定生成失败: {type(e).__name__}: {e}")
    emit("bible", 100, "世界观设定完成")
    return out({"ok": True, "book": name, "file": p.name,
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
        "worldbible": "世界观设定.md",   # 独立世界观阶段产物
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

    for name in ("ping", "books", "list-world-books", "model-config-get"):
        sub.add_parser(name)
    p = sub.add_parser("model-config-set")
    p.add_argument("--data", required=True, help='JSON: {"writer":["agnes3","glm_flash"],...}')

    for name in ("status", "chapters", "rules"):
        p = sub.add_parser(name)
        p.add_argument("--book", default=None)

    for name in ("read", "outline", "write", "check", "pipeline"):
        p = sub.add_parser(name)
        p.add_argument("--book", default=None)
        p.add_argument("--chapter", "-c", type=int, required=True)

    p = sub.add_parser("init-book")
    p.add_argument("--title", required=True)
    p.add_argument("--settings", default="",
                   help="设定问卷 JSON（可选，不填=让 AI 决定）")
    p.add_argument("--genre", default="")
    p.add_argument("--protagonist", default="")
    p.add_argument("--idea", default="")
    p.add_argument("--bench", default="")
    # 风格预设（2026-11-10）：建书时直接定字数/爽点密度/调性
    p.add_argument("--style-preset", default="",
                   choices=["", "power-fantasy", "tragedy", "suspense"],
                   help="power-fantasy=番茄爽文(2500-3000字/每章至少1爽点) "
                        "tragedy=悲剧向(3000-4000/无爽点) suspense=悬疑")

    # 风格预设（单独设置，用于已存在的书）
    p = sub.add_parser("set-style", help="设置本书的章节参数（字数/爽点/调性）")
    p.add_argument("--book", default=None)
    p.add_argument("--preset", required=True,
                   choices=["power-fantasy", "tragedy", "suspense"])
    p = sub.add_parser("get-style", help="查看本书的章节参数")
    p.add_argument("--book", default=None)

    # 总纲流水线
    p = sub.add_parser("outline-state")
    p.add_argument("--book", default=None)
    p = sub.add_parser("outline-new")
    p.add_argument("--book", default=None)
    p.add_argument("--idea", default="")
    p.add_argument("--bench", default="")
    p.add_argument("--regen", action="store_true", help="清掉旧候选/评审后重新生成")
    p = sub.add_parser("outline-pick")
    p.add_argument("--book", default=None)
    p.add_argument("--cand", required=True)
    p.add_argument("--chapters", type=int, default=10)
    p = sub.add_parser("world-bible")
    p.add_argument("--book", default=None)
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("import-world-book")
    p.add_argument("--book", default=None)
    p.add_argument("--file", required=True, help="外部 WorldBook md 路径")
    p.add_argument("--force", action="store_true")
    p.add_argument("--keep-raw", action="store_true")
    p = sub.add_parser("create-from-worldbook", help="从 WorldBook 一步建书（世界观上游）")
    p.add_argument("--book", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--protagonist", default="")
    p.add_argument("--genre", default="")
    p.add_argument("--idea", default="")
    p.add_argument("--bench", default="")
    p.add_argument("--force", action="store_true")
    # 书管理
    p = sub.add_parser("switch-book")
    p.add_argument("--name", required=True)
    p = sub.add_parser("delete-book")
    p.add_argument("--book", default=None)
    p.add_argument("--confirm-name", required=True)
    p.add_argument("--purge", action="store_true")

    # 日志
    p = sub.add_parser("job-log")
    p.add_argument("--job-id", required=True)
    p.add_argument("--book", default=None)
    p.add_argument("--since", type=int, default=0)
    p = sub.add_parser("logs-index")
    p.add_argument("--book", default=None)

    # 编辑
    p = sub.add_parser("edit-fact")
    p.add_argument("--book", default=None)
    p.add_argument("--op", required=True, choices=["update", "add", "delete"])
    p.add_argument("--entity", required=True)
    p.add_argument("--attribute", required=True)
    p.add_argument("--value", default="")
    p.add_argument("--entity-type", default="character")
    p.add_argument("--category", default="subplot")
    p.add_argument("--chapter", type=int, default=0)

    p = sub.add_parser("edit-entity")
    p.add_argument("--book", default=None)
    p.add_argument("--op", required=True, choices=["register", "update"])
    p.add_argument("--code", default="")
    p.add_argument("--name", default="")
    p.add_argument("--kind", default="character")
    p.add_argument("--entity-type", default="")
    p.add_argument("--attributes", default="")
    p.add_argument("--patch", default="")
    p.add_argument("--chapter", type=int, default=0)

    p = sub.add_parser("edit-relation")
    p.add_argument("--book", default=None)
    p.add_argument("--op", default="upsert", choices=["upsert", "delete"])
    p.add_argument("--code", default="")
    p.add_argument("--from-name", default="")
    p.add_argument("--to-name", default="")
    p.add_argument("--relation", default="")
    p.add_argument("--chapter", type=int, default=0)

    p = sub.add_parser("edit-foreshadow")
    p.add_argument("--book", default=None)
    p.add_argument("--code", required=True)
    p.add_argument("--patch", required=True)

    p = sub.add_parser("snapshots")
    p.add_argument("--book", default=None)
    p = sub.add_parser("restore")
    p.add_argument("--book", default=None)
    p.add_argument("--stamp", required=True)

    # 工坊 v2 导演台 / 游戏化
    p = sub.add_parser("game-state")
    p.add_argument("--book", default=None)
    p.add_argument("--chapter", "-c", type=int, required=True)
    p = sub.add_parser("plan-add")
    p.add_argument("--book", default=None)
    p.add_argument("--chapter", "-c", type=int, required=True)
    p.add_argument("--kind", required=True,
                   choices=["wound", "gain", "lose", "status", "equip",
                            "foreshadow", "event"])
    p.add_argument("--detail", required=True)
    p.add_argument("--entity", default="")
    p.add_argument("--code", default="")
    p.add_argument("--check-words", default="")
    p = sub.add_parser("plan-delete")
    p.add_argument("--book", default=None)
    p.add_argument("--chapter", "-c", type=int, required=True)
    p.add_argument("--id", type=int, required=True)
    p = sub.add_parser("plan-set-applied")
    p.add_argument("--book", default=None)
    p.add_argument("--chapter", "-c", type=int, required=True)
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--applied", type=int, default=1, choices=[0, 1])
    p = sub.add_parser("plan-reconcile")
    p.add_argument("--book", default=None)
    p.add_argument("--chapter", "-c", type=int, required=True)
    p = sub.add_parser("plan-timeline")
    p.add_argument("--book", default=None)
    p.add_argument("--entity", required=True)

    p = sub.add_parser("world")
    p.add_argument("--book", default=None)
    p = sub.add_parser("entity")
    p.add_argument("--book", default=None)
    p.add_argument("--code", default="")
    p.add_argument("--name", default="")
    p = sub.add_parser("facts")
    p.add_argument("--book", default=None)
    p.add_argument("--entity", default="")
    p.add_argument("--limit", type=int, default=500)
    p = sub.add_parser("health")
    p.add_argument("--book", default=None)
    p = sub.add_parser("clean-partials")
    p.add_argument("--book", default=None)
    p.add_argument("--also-empty", action="store_true")
    p = sub.add_parser("read-outline")
    p.add_argument("--book", default=None)
    p.add_argument("--kind", default="report",
                   choices=["cand", "report", "final", "volume", "research", "worldbible"])
    p.add_argument("--cand", default="")

    args = ap.parse_args()
    try:
        if args.cmd == "ping":
            return action_ping()
        if args.cmd == "books":
            return action_books()
        if args.cmd == "list-world-books":
            return action_list_world_books()
        if args.cmd == "model-config-get":
            return action_model_config_get()
        if args.cmd == "model-config-set":
            try:
                payload = json.loads(args.data or "{}")
            except json.JSONDecodeError as e:
                return fail(f"--data JSON 解析失败: {e}")
            return action_model_config_set(payload)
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
        if args.cmd == "set-style":
            return action_set_style(args.book, args.preset)
        if args.cmd == "get-style":
            return action_get_style(args.book)
        if args.cmd == "outline-state":
            return action_outline_state(args.book)
        if args.cmd == "outline-new":
            return action_outline_new(args.book, args.idea, args.bench,
                                      getattr(args, "regen", False))
        if args.cmd == "outline-pick":
            return action_outline_pick(args.book, args.cand, args.chapters)
        if args.cmd == "world-bible":
            return action_world_bible(args.book, args.force)
        if args.cmd == "import-world-book":
            return action_import_world_book(args.book, args.file, args.force,
                                            args.keep_raw)
        if args.cmd == "create-from-worldbook":
            return action_create_from_worldbook(args.book, args.file,
                                                args.protagonist, args.genre,
                                                args.idea, args.bench, args.force)
        if args.cmd == "read-outline":
            return action_read_outline(args.book, args.kind, args.cand)
        if args.cmd == "switch-book":
            return action_switch_book(args.name)
        if args.cmd == "delete-book":
            return action_delete_book(args.book, args.confirm_name, args.purge)
        if args.cmd == "job-log":
            return action_job_log(args.job_id, args.since, args.book)
        if args.cmd == "logs-index":
            return action_logs_index(args.book)
        if args.cmd == "edit-fact":
            return action_edit_fact(args)
        if args.cmd == "edit-entity":
            return action_edit_entity(args)
        if args.cmd == "edit-relation":
            return action_edit_relation(args)
        if args.cmd == "edit-foreshadow":
            return action_edit_foreshadow(args)
        if args.cmd == "snapshots":
            return action_snapshots(args.book)
        if args.cmd == "restore":
            return action_restore(args.book, args.stamp)
        if args.cmd == "game-state":
            return action_game_state(args.book, args.chapter)
        if args.cmd == "plan-add":
            return action_plan_add(args)
        if args.cmd == "plan-delete":
            return action_plan_delete(args)
        if args.cmd == "plan-set-applied":
            return action_plan_set_applied(args)
        if args.cmd == "plan-reconcile":
            return action_plan_reconcile(args.book, args.chapter)
        if args.cmd == "plan-timeline":
            return action_plan_timeline(args.book, args.entity)
        if args.cmd == "world":
            return action_world(args.book)
        if args.cmd == "entity":
            return action_entity(args.book, args.code, args.name)
        if args.cmd == "facts":
            return action_facts(args.book, args.entity, args.limit)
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
