# -*- coding: utf-8 -*-
"""novel_tools_api.py — 给 DSH 会话工具调用的统一入口（架构纠偏 · 2026-11-11）

## 为什么单独一个文件

`novel_api.py` 是给插件 UI 用的（走 HTTP + JobRunner，要返回进度流）。
本文件是给 **DSH 会话工具** 用的：一次调用一个动作，返回 JSON，无进度流。

两者共用底层（book_snapshot / story_state / book_context 等），不重复实现。

## 子命令

    save-chapter    --data '{...}'    存正文 + 一次性回填伏笔/角色状态
    save-foreshadow --data '{...}'    单独增改一条伏笔
    save-character  --data '{...}'    单独更新角色状态
    save-outline    --data '{...}'    存 worldbook/outline/volume/arc/chapter_beat
    check           --data '{...}'    跑确定性检查（style/world/all）

## 硬约束

- **不写任何全局记忆**，只读写本地文件
- 所有输出必须是单行 JSON（工具层直接 parse），日志走 stderr
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import safe_io

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass


def out(d: dict) -> None:
    """输出单行 JSON 到 stdout。"""
    print(json.dumps(d, ensure_ascii=False))


def para(text: str) -> int:
    """数中文字数（不含标点空白）。"""
    return len(re.sub(r"[^\u4e00-\u9fff]", "", text or ""))


def _meta(book: str) -> dict:
    p = bc.meta_path(book)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_meta(book: str, meta: dict) -> None:
    safe_io.write_text_atomic(
        bc.meta_path(book),
        json.dumps(meta, ensure_ascii=False, indent=1),
        mark_complete=False)


def _chapters_dir(book: str) -> Path:
    d = bc.chapters_dir(book)
    d.mkdir(parents=True, exist_ok=True)
    return d


# ─────────────────────────────────────────────────────────────────
# save-chapter：存正文 + 回填（最重要）
# ─────────────────────────────────────────────────────────────────

def cmd_save_chapter(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    chapter = int(data.get("chapter") or 0)
    text = data.get("text") or ""
    if not book or chapter <= 0 or not text.strip():
        return {"ok": False, "error": "book / chapter / text 三者必填"}

    if not bc.book_root(book).exists():
        return {"ok": False,
                "error": f"书库/<{book}> 不存在。先用 novel_list_books 确认书名。"}

    # ---- 1. 写正文 ----
    title = (data.get("title") or "").strip()
    body = text.strip()
    if not body.startswith("#"):
        body = f"# 第{chapter}章 {title}\n\n{body}" if title else f"# 第{chapter}章\n\n{body}"

    p = _chapters_dir(book) / f"第{chapter:02d}章.md"
    if p.exists():
        try:
            p.with_suffix(".md.bak").write_text(
                p.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    safe_io.write_text_atomic(p, body, mark_complete=False)

    result = {
        "ok": True,
        "book": book,
        "chapter": chapter,
        "file": str(p),
        "chars": para(body),
        "new_foreshadows": 0,
        "resolved_foreshadows": 0,
        "character_states": 0,
    }

    # ---- 2. 回填新伏笔 ----
    try:
        import book_snapshot as bs
        for fs in (data.get("new_foreshadows") or []):
            if not isinstance(fs, dict) or not fs.get("content"):
                continue
            fs = dict(fs)
            fs.setdefault("status", "已埋")
            fs.setdefault("planted_chapter", chapter)
            bs.save_foreshadow(book, fs)
            result["new_foreshadows"] += 1
    except Exception as e:
        result["warn_foreshadow"] = f"{type(e).__name__}: {e}"

    # ---- 3. 回填回收的伏笔 ----
    try:
        import story_state as ss
        for rf in (data.get("resolved_foreshadows") or []):
            if not isinstance(rf, dict):
                continue
            fid = rf.get("id") or rf.get("code")
            if not fid:
                continue
            if ss.resolve_foreshadow(book, fid, chapter):
                result["resolved_foreshadows"] += 1
    except Exception as e:
        result["warn_resolve"] = f"{type(e).__name__}: {e}"

    # ---- 4. 回填角色状态 ----
    try:
        import book_snapshot as bs
        for st in (data.get("character_states") or []):
            if not isinstance(st, dict) or not st.get("character"):
                continue
            st = dict(st)
            st["chapter"] = chapter
            name = st.pop("character")
            bs.save_character_state(book, name, st)
            result["character_states"] += 1
    except Exception as e:
        result["warn_character"] = f"{type(e).__name__}: {e}"

    # ---- 4.5 回填物品/装备（第 1 层）+ 校验（第 2 层）----
    #
    # 会话写完一章时通过 items 字段把「这章出现的装备/物品/宠物」带进来。
    # items_ledger 负责：
    #   · 归一化判重（同义词合并，不产生重复条目）
    #   · 校验（太笼统的词拒收、非法类别纠正、归属检查）
    #   · 返回 warnings，由 tool 层报给用户
    try:
        import items_ledger as il
        r = il.upsert_from_chapter(book, chapter, data.get("items") or [])
        result["items_created"] = r["created"]
        result["items_updated"] = r["updated"]
        result["items_total"] = r["total"]
        if r["warnings"]:
            result["item_warnings"] = r["warnings"]

        # 纯台账侧的跨章一致性检查
        au = il.audit(book, chapter)
        if au["issue_count"]:
            result["item_issues"] = [
                f"[{i['level']}] {i['type']}: {i['detail']}"
                for i in au["issues"][:8]
            ]

        # 文本侧：找正文里出现但台账没有的东西（只提示，不登记）
        ct = il.check_text(book, body, chapter)
        if ct["candidates"]:
            result["item_candidates"] = [
                f"{c['word']}（出现 {c['count']} 次）"
                for c in ct["candidates"][:8]
            ]
    except Exception as e:
        result["warn_items"] = f"{type(e).__name__}: {e}"

    # ---- 5. 更新 meta 的当前章节 ----
    try:
        meta = _meta(book)
        if int(meta.get("current_chapter") or 0) < chapter:
            meta["current_chapter"] = chapter
            _save_meta(book, meta)
    except Exception:
        pass

    # ---- 6. 状态衰减（老的轻伤自动愈合）----
    try:
        import story_state as ss
        n = ss.decay_character_state(book, chapter)
        if n:
            result["decayed_injuries"] = n
    except Exception:
        pass

    # ---- 7. 字数门槛提示（软提示，不阻止保存）----
    # 2026-11-12 修：原来一律读 book.json 的 word_min=2500，
    # 但范式「藏拙期变体」允许 2200-2800，作家按变体写 2200 字
    # 会被误报 warn_length、publish 也报 chars_ok:false。
    # 统一改走 book_settings.chapter_word_range（按章判定）。
    try:
        import book_settings as bs2
        wmin, wmax, mode = bs2.chapter_word_range(book, chapter)
        if wmin and result["chars"] < wmin:
            result["warn_length"] = (
                f"本章 {result['chars']} 字，低于{mode}门槛 {wmin} 字。"
                f"如需补足，请在会话里续写后再次调用本工具（会覆盖并保留 .bak）。")
        elif wmax and result["chars"] > wmax:
            result["warn_length"] = (
                f"本章 {result['chars']} 字，超出{mode}上限 {wmax} 字。")
        result["word_range"] = {"min": wmin, "max": wmax, "mode": mode}
    except Exception:
        pass

    return result


# ─────────────────────────────────────────────────────────────────
# save-foreshadow / save-character
# ─────────────────────────────────────────────────────────────────

def cmd_save_foreshadow(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    if not book or not data.get("content"):
        return {"ok": False, "error": "book / content 必填"}
    try:
        import book_snapshot as bs
        r = bs.save_foreshadow(book, data)
        return {"ok": True, "book": book,
                "total": len(r.get("items") or []),
                "stats": r.get("stats", {})}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def cmd_save_character(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    name = (data.get("character") or "").strip()
    if not book or not name:
        return {"ok": False, "error": "book / character 必填"}
    try:
        import book_snapshot as bs
        st = dict(data)
        st.pop("book", None)
        st.pop("character", None)
        bs.save_character_state(book, name, st)
        return {"ok": True, "book": book, "character": name}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ─────────────────────────────────────────────────────────────────
# save-outline：worldbook / outline / volume / arc / chapter_beat
# ─────────────────────────────────────────────────────────────────

def _target_path(book: str, kind: str, volume: int, chapter: int) -> Path:
    od = bc.outline_dir(book)
    od.mkdir(parents=True, exist_ok=True)
    if kind == "worldbook":
        return bc.worldview_path(book)
    if kind == "outline":
        return od / "总纲.md"
    if kind == "volume":
        return od / f"卷纲_第{volume}卷.md"
    if kind == "arc":
        return od / f"卷弧_第{volume}卷.md"
    if kind == "chapter_beat":
        return od / f"细纲_第{chapter:02d}章.md"
    raise ValueError(f"未知 kind: {kind}")


def cmd_save_outline(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    kind = (data.get("kind") or "").strip()
    content = data.get("content") or ""
    volume = int(data.get("volume") or 1)
    chapter = int(data.get("chapter") or 0)

    if not book or not kind or not content.strip():
        return {"ok": False, "error": "book / kind / content 必填"}
    if kind in ("volume", "arc") and volume <= 0:
        return {"ok": False, "error": "kind=volume/arc 需要 volume 参数"}
    if kind == "chapter_beat" and chapter <= 0:
        return {"ok": False, "error": "kind=chapter_beat 需要 chapter 参数"}

    try:
        p = _target_path(book, kind, volume, chapter)
    except ValueError as e:
        return {"ok": False, "error": str(e)}

    # 旧版备份
    if p.exists():
        try:
            p.with_suffix(p.suffix + ".bak").write_text(
                p.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass

    safe_io.write_text_atomic(p, content.strip(), mark_complete=False)

    # 存世界观时同步 book.json 的来源标记
    if kind == "worldbook":
        try:
            meta = _meta(book)
            meta["worldview_source"] = "session"
            meta["worldview_updated_at"] = datetime.now().isoformat(timespec="seconds")
            _save_meta(book, meta)
        except Exception:
            pass

    return {"ok": True, "book": book, "kind": kind, "file": str(p),
            "chars": len(content)}


# ─────────────────────────────────────────────────────────────────
# check：确定性检查（不调模型）
# ─────────────────────────────────────────────────────────────────

def cmd_check(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    chapter = int(data.get("chapter") or 0)
    kind = (data.get("kind") or "all").strip()
    text = data.get("text") or ""

    if not book or chapter <= 0:
        return {"ok": False, "error": "book / chapter 必填"}

    # 没传正文就从书库读
    if not text.strip():
        p = bc.chapters_dir(book) / f"第{chapter:02d}章.md"
        if not p.exists():
            return {"ok": False,
                    "error": f"找不到第{chapter:02d}章正文，请传 text 或先保存正文"}
        text = p.read_text(encoding="utf-8")

    issues = []
    summary = {"chars": para(text)}

    # ---- 文风检查 ----
    if kind in ("style", "all"):
        try:
            import style_consistency_check as sc
            from pathlib import Path as _P
            tmp = bc.chapters_dir(book) / f"_check_{chapter:02d}.md"
            tmp.write_text(text, encoding="utf-8")
            try:
                r = sc.analyze_chapter(tmp)
            finally:
                tmp.unlink(missing_ok=True)
            for k in ("god_perspective", "mind_narration",
                      "generic_phrases", "missing_actions"):
                if r.get(k):
                    issues.append({"level": "P1", "cat": f"style.{k}",
                                   "detail": r[k]})
            if r.get("total_images") and r["total_images"] > 4:
                issues.append({"level": "P1", "cat": "style.意象密度",
                               "detail": f"全章意象 {r['total_images']} 次，超过 4 次上限"})
            summary["style"] = {k: r.get(k) for k in
                                ("word_count", "total_images", "mind_ratio",
                                 "god_perspective")}
        except Exception as e:
            issues.append({"level": "info", "cat": "style",
                           "detail": f"检查跳过: {type(e).__name__}: {e}"})

    # ---- 世界观检查 ----
    if kind in ("world", "all"):
        try:
            import world_check as wc
            from pathlib import Path as _P
            tmp = bc.chapters_dir(book) / f"_wcheck_{chapter:02d}.md"
            tmp.write_text(text, encoding="utf-8")
            try:
                # 2026-11-11 修：原代码调 wc.check_chapter()，但该函数不存在。
                # world_check 的真实入口是 check_file(path, chapter_num)。
                r = wc.check_file(str(tmp), chapter)
            finally:
                tmp.unlink(missing_ok=True)
            for it in (r.get("issues") or []):
                # 2026-11-12 修：world_check 的级别字段是 `severity`，不是 `level`。
                # 原代码用 it.get("level", "P1") 取不到就一律默认 P1，
                # 于是 4 个 P2 被虚报成 P1（打磨会话早就报过，一直没修）。
                # 后果：质检/打磨看到的 P1 数虚高，无法判断「改前改后 P1 有没有增加」，
                # 直接污染打磨的「P1 不增加」验收线。
                lv = it.get("severity") or it.get("level") or "P1"
                issues.append({"level": lv,
                               "cat": "world." + str(it.get("type", "?")),
                               "detail": it.get("detail") or it.get("message")})
            summary["world"] = {"p0": r.get("p0_count", 0),
                                "p1": r.get("p1_count", 0)}
        except Exception as e:
            issues.append({"level": "info", "cat": "world",
                           "detail": f"检查跳过: {type(e).__name__}: {e}"})

    # ---- AI 腔检查（来自 writing-dna-skill 的规则集，2026-11-11 接入）----
    #
    # style_consistency_check 是黑名单（禁用词/模板句），抓不到新出现的 AI 腔。
    # ai_tone_check 是规则化的（翻案腔/破折号/提示语冒号/序数词标题/
    # 拟人喻体/具体数据被概括/禁用起手式/翻译腔 3 种/段首零主语），
    # 每条带实测倍率，比黑名单精确。两者都跑。
    if kind in ("style", "all"):
        try:
            import ai_tone_check as at
            r = at.check(text)
            for it in (r.get("issues") or []):
                issues.append({
                    "level": it["level"],
                    "cat": f"aiTone.{it['rule']}",
                    "detail": (f"{it['count']} 处（{it['per_1k']}/千字）"
                               f"｜例：{' / '.join(str(s)[:24] for s in it['samples'][:2])}"
                               + (f"｜{it['note']}" if it.get("note") else "")),
                })
            summary["aiTone"] = {"p0": r["p0_rules"], "p1": r["p1_rules"]}
        except Exception as e:
            issues.append({"level": "info", "cat": "aiTone",
                           "detail": f"检查跳过: {type(e).__name__}: {e}"})

    # ---- 跨章重复检查（2026-11-12 新增）----
    #
    # 实报问题：第 2 章把第 1 章的骨架整段搬过来，只换了人名与几处名词。
    # 之前的四个检查器（style / world / aiTone / 意象）**全部只看单章内部**，
    # 没有任何一项做跨章比对，所以这种「换皮复写」全链路绿灯。
    # chapter_dup_check 只做跨章骨架比对，补的就是这个空档。
    if kind in ("dup", "all"):
        try:
            import chapter_dup_check as dc
            r = dc.check_chapter(book, chapter, text=text)
            for it in (r.get("issues") or []):
                issues.append({"level": it["level"], "cat": it["cat"],
                               "detail": it["detail"]})
            summary["dup"] = {"p0": r.get("p0_count", 0),
                              "p1": r.get("p1_count", 0),
                              "compared_with": r.get("compared_with", [])}
        except Exception as e:
            issues.append({"level": "info", "cat": "dup",
                           "detail": f"检查跳过: {type(e).__name__}: {e}"})

    p0 = [i for i in issues if str(i.get("level")).upper() == "P0"]
    return {
        "ok": True,
        "book": book,
        "chapter": chapter,
        "summary": summary,
        "p0_count": len(p0),
        "p1_count": len([i for i in issues if str(i.get("level")).upper() == "P1"]),
        "issues": issues[:40],
        "note": "这是机械检查，查不出人设崩/逻辑漏洞/情绪不到位——那些要靠审阅。",
    }


def cmd_items(data: dict) -> dict:
    """物品台账：列出 / 跨章校验 / 正文候选抽取。"""
    book = (data.get("book") or "").strip()
    if not book:
        return {"ok": False, "error": "book 必填"}
    try:
        import items_ledger as il
        action = (data.get("action") or "list").strip()
        if action == "audit":
            return {"ok": True, **il.audit(book, int(data.get("chapter") or 999))}
        if action == "check-text":
            txt = data.get("text") or ""
            ch = int(data.get("chapter") or 0)
            # 没传正文时从书库读该章（工具层常不传，让它自己找）
            if not txt.strip() and ch > 0:
                p = bc.chapters_dir(book) / f"第{ch:02d}章.md"
                if p.exists():
                    txt = p.read_text(encoding="utf-8")
            return {"ok": True, **il.check_text(book, txt, ch)}
        # 默认 list
        return {"ok": True, "items": il.list_items(
            book, data.get("owner"), data.get("kind"), data.get("status"))}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ─────────────────────────────────────────────────────────────────
# book-meta：篇幅规划写进 book.json（2026-11-11 新增）
#
# 为什么需要：
#   调研会话在立项表里写「3 卷 × 70 章 × 2500 字 ≈ 52 万」，这只是 markdown
#   文本，代码完全不知道。结果：
#     · volume_of_chapter() 的第 3 级判定（chapters_per_volume 推算）永远走不通
#     · novel_audit 无法检查「计划 3 卷实际写了 5 卷」这类偏离
#     · 用户自己算错（120万 vs 63万）系统不会提醒
#   本命令把这些数字真正写进 book.json，并做一致性校验。
# ─────────────────────────────────────────────────────────────────

def cmd_book_meta(data: dict) -> dict:
    book = (data.get("book") or "").strip()
    if not book:
        return {"ok": False, "error": "book 必填"}
    if not bc.book_root(book).exists():
        return {"ok": False, "error": f"书库/<{book}> 不存在"}

    meta = _meta(book)
    warnings = []
    updated = {}

    # ---- 数值字段（0 或 None 表示不改）----
    NUM_FIELDS = ("volume_count", "chapters_per_volume", "target_words",
                  "word_min", "word_max", "payoff_per_chapter")
    for k in NUM_FIELDS:
        v = data.get(k)
        if v in (None, "", 0):
            continue
        try:
            v = int(v)
        except (TypeError, ValueError):
            warnings.append(f"{k}={data.get(k)!r} 不是整数，已忽略")
            continue
        if v < 0:
            warnings.append(f"{k} 不能为负，已忽略")
            continue
        if k in ("word_min", "word_max", "payoff_per_chapter"):
            meta.setdefault("settings", {})[k] = v
        else:
            meta[k] = v
        updated[k] = v

    # 文本字段
    for k in ("title", "genre", "protagonist", "one_line_idea", "platform"):
        v = data.get(k)
        if v:
            meta[k] = str(v)
            updated[k] = v

    # ---- 一致性校验（这是本命令的核心价值）----
    vc = int(meta.get("volume_count") or 0)
    cpv = int(meta.get("chapters_per_volume") or 0)
    tw = int(meta.get("target_words") or 0)
    st = meta.get("settings") or {}
    wmin = int(st.get("word_min") or 0)
    wmax = int(st.get("word_max") or 0)

    calc = {}
    if vc and cpv:
        total_ch = vc * cpv
        calc["total_chapters"] = total_ch
        if wmin:
            calc["min_words"] = total_ch * wmin
        if wmax:
            calc["max_words"] = total_ch * wmax

    if tw and calc.get("min_words"):
        lo, hi = calc["min_words"], calc.get("max_words") or calc["min_words"]
        if tw < lo * 0.95 or tw > hi * 1.05:
            warnings.append(
                f"总字数对不上：{vc}卷 × {cpv}章 × {wmin}-{wmax}字 "
                f"= {lo//10000}-{hi//10000} 万字，"
                f"但 target_words 写的是 {tw//10000} 万。"
                f"（要么改卷数/章数/单章字数，要么改目标字数）")

    if vc and not cpv:
        warnings.append("设了 volume_count 但没设 chapters_per_volume，"
                        "无法推算总章数")
    if cpv and not vc:
        warnings.append("设了 chapters_per_volume 但没设 volume_count，"
                        "卷号推算的上限是 0（会一直返回 0）")

    # ---- 写回 ----
    _save_meta(book, meta)

    return {
        "ok": True,
        "book": book,
        "updated": updated,
        "current": {
            "volume_count": vc or None,
            "chapters_per_volume": cpv or None,
            "target_words": tw or None,
            "word_min": wmin or None,
            "word_max": wmax or None,
        },
        "calculated": calc,
        "warnings": warnings,
        "note": ("这些数字现在写进了 book.json，系统会用它们："
                 "① 卷号反推（第N章属第几卷）"
                 "② novel_audit 检查「实际写了多少 vs 计划多少」"
                 "③ 单章字数由 novel_check 校验"),
    }


def cmd_search(data: dict) -> dict:
    """跨章检索：找前文怎么写、某角色出现位置、时间线。"""
    book = (data.get("book") or "").strip()
    if not book:
        return {"ok": False, "error": "book 必填"}
    try:
        import novel_search_lib as ns
        action = (data.get("action") or "search").strip()
        if action == "mentions":
            return {"ok": True, **ns.find_mentions(book, data.get("name") or "")}
        if action == "timeline":
            return {"ok": True, **ns.timeline(book)}
        return {"ok": True, **ns.search_chapters(
            book, data.get("query") or "",
            (data.get("scope") or "all"))}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def cmd_audit(data: dict) -> dict:
    """全书体检（跨章）+ 发布元数据。"""
    book = (data.get("book") or "").strip()
    if not book:
        return {"ok": False, "error": "book 必填"}
    try:
        import book_audit as ba
        action = (data.get("action") or "audit").strip()
        if action == "publish":
            return ba.publish_meta(book, int(data.get("chapter") or 0))
        return ba.audit_book(book)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ─────────────────────────────────────────────────────────────────
# 入口
# ─────────────────────────────────────────────────────────────────

CMDS = {
    "save-chapter": cmd_save_chapter,
    "save-foreshadow": cmd_save_foreshadow,
    "save-character": cmd_save_character,
    "save-outline": cmd_save_outline,
    "check": cmd_check,
    "items": cmd_items,
    "search": cmd_search,
    "audit": cmd_audit,
    "book-meta": cmd_book_meta,
}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=list(CMDS))
    ap.add_argument("--data", required=True, help="JSON 参数")
    args = ap.parse_args()

    try:
        data = json.loads(args.data)
    except json.JSONDecodeError as e:
        out({"ok": False, "error": f"参数不是合法 JSON: {e}"})
        return 2

    try:
        r = CMDS[args.cmd](data)
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        r = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    out(r)
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
