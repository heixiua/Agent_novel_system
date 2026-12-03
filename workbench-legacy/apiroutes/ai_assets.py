"""AI / 资产 / 角色相关 POST 路由（从 server.py 的 do_POST 整段外移）

自动提取（2026-11-30，M3 拆文件）。提取只做 self→h 与缩进调整，不改业务逻辑。

覆盖路由：
  # /api/tasks/<id>/(resume|retry)  断点续跑 / 重跑（地基③：长任务可恢复）
  # /api/chapter/<book>/<n>[/save]  存正文（target=work/final/export）
  # /api/feedback/<book>/<n>  人对 AI 意见的决定落盘（宪法铁律5：不满意=落盘反馈）
  # /api/waivers/<book>  写保留白名单
  # /api/memory/<book>  写全书记忆层（增/改/删条目）
  # /api/foreshadow/<book>/write  新建悬念 / 升态确认（O3 自我迭代第2个优化点）
  # /api/chapter/<book>/<n>/rollback  回滚工作稿
  # /api/gate/<book>/<n>  跑闸门
  # /api/rewrite  选中段重写
  # /api/chat  AI对话
  # /api/gen_title  生成书名候选（建书弹窗）
  # /api/gen_intro  生成简介候选（建书弹窗）
  # /api/review  AI审稿（马良模板：分三类/附原句/不打分）
  # /api/asset_draft/<book>   N2：agent 生成资产草稿 → 存待审区（人不确认不写真源）
  # /api/asset_drafts/<book>  列出待审草稿
  # /api/edittext/<book>  编辑资产文本文件（章纲卡/细纲/世界观等 md）
  # /api/asset_adopt/<book>   确认采纳：把草稿写进真源（备份+审计）
  # /api/style  文风特征检查（照马良：真人基准带 + 超标倍数 + 逐段样本）
  # /api/book/create  建书（真正落盘：目录结构 + 最小 canon）
  # /api/fill_card  角色卡 AI 补全（喂口径表，出候选不落 canon）
  # /api/card_adopt  采纳角色卡候选到 canon/characters.json（人确认后写，带审计）
  # /api/character/<book>/<name>/save  编辑设定卡写回（O2，人改才写，备份+审计）
  # /api/character/<book>/create  新建角色（O2，人建才写，备份+审计+防重名）
"""
from __future__ import annotations
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from infra.io_utils import (send_json, read_body, jload, md5_of, backup_current,
                            audit_save, check_idempotent, remember_idempotent)
from infra.paths import BOOKS, ENG_ROOT, ARCHIVE, EXPORT, STATIC, chapter_path


def handle(h, parts, method=None, query=None):
    """返回 True 表示已处理。只认自己负责的路由，其余返回 False。"""
    if method is not None and method != "POST":
        return False
    if len(parts) < 2 or parts[0] != "api":
        return False
    key = parts[1]
    OWNED = ("asset_draft", "asset_drafts", "edittext", "asset_adopt", "style",
             "book", "fill_card", "card_adopt", "character",
             "rewrite", "continue", "chat", "gen_title", "gen_intro", "review",
             "gate", "feedback", "waivers", "memory", "foreshadow",
             "chapter")
    if key not in OWNED:
        return False
    p = "/" + "/".join(parts)
    return _dispatch(h, parts, p)


def _dispatch(h, parts, p):
    # /api/tasks/<id>/(resume|retry)  断点续跑 / 重跑（地基③：长任务可恢复）
    if (len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks"
            and parts[3] in ("resume", "retry")):
        sys.path.insert(0, str(STATIC))
        try:
            import importlib
            import tasks.store as _tstore
            importlib.reload(_tstore)
            _tstore.init_db()
        except Exception as e:
            send_json(h, 500, {"ok": False, "error": f"tasks 模块加载失败：{e}"}); return
        tid = parts[2]
        try:
            nid = (_tstore.resume_task(tid) if parts[3] == "resume"
                   else _tstore.retry_task(tid))
            send_json(h, 200, {"ok": True, "new_task": nid,
                                  "chain": _tstore.resume_chain(nid)}); return
        except ValueError as e:
            send_json(h, 400, {"ok": False, "error": str(e)}); return

    # /api/chapter/<book>/<n>[/save]  存正文（target=work/final/export）
    if len(parts) in (4, 5) and parts[0] == "api" and parts[1] == "chapter" \
            and (len(parts) == 4 or parts[4] == "save"):
        book, n = parts[2], int(parts[3])
        data = read_body(h)
        text = data.get("text", "")
        target = data.get("target", "work")
        if target not in ("work", "final", "export"):
            send_json(h, 400, {"ok": False, "error": "target 只能是 work/final/export"}); return
        # 定稿/导出要显式二次确认
        if target in ("final", "export") and data.get("confirm") is not True:
            send_json(h, 400, {"ok": False, "error": f"target={target} 需 confirm:true 二次确认"}); return
        f = target_path(book, n, target)
        f.parent.mkdir(parents=True, exist_ok=True)
        # 乐观锁：expected_md5 不符则 409，防覆盖他人改动
        expected = (data.get("expected_md5") or "").upper()
        if expected and f.is_file() and md5_of(f)[:12] != expected[:12]:
            send_json(h, 409, {"ok": False, "error": "文件已被改动（md5 不符），请刷新后重试",
                                  "current_md5": md5_of(f)[:12]}); return
        bak = backup_current(book, n, f)
        with open(f, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
        new_md5 = md5_of(f)
        audit_save(book, n, target, new_md5, data.get("note", ""))
        send_json(h, 200, {"ok": True, "file": f.name, "target": target,
                              "md5": new_md5[:12], "bytes": f.stat().st_size,
                              "backup_ref": str(bak.relative_to(ENG_ROOT)) if bak else None,
                              "audit_ref": str(AUDIT.relative_to(ENG_ROOT))}); return

    # /api/feedback/<book>/<n>  人对 AI 意见的决定落盘（宪法铁律5：不满意=落盘反馈）
    if len(parts) == 5 and parts[0] == "api" and parts[1] == "feedback" and parts[4] == "decide":
        book, n = parts[2], int(parts[3])
        data = read_body(h)
        fbdir = ENG_ROOT / "05_审核台" / "feedback"
        fbdir.mkdir(parents=True, exist_ok=True)
        # 毫秒时间戳 + source，避免同一秒内多次反馈互相覆盖（曾踩坑）
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3] + "_" + str(data.get("source", "review"))
        rec = {"ts": ts, "book": book, "chapter": n,
               "source": data.get("source", "review"),  # review/gate/rewrite/style/card
               "decision": data.get("decision"),         # accept/reject/keep
               "item": data.get("item", ""), "quote": data.get("quote", ""),
               "reason": data.get("reason", "")}
        f = fbdir / f"{book}_第{n:02d}章_{ts}.md"
        lines = [f"# 反馈 · {book} 第{n}章", "",
                 f"- 来源：{rec['source']}", f"- 决定：{rec['decision']}",
                 f"- 意见：{rec['item']}", f"- 原句：{rec['quote']}",
                 f"- 理由：{rec['reason']}"]
        f.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        send_json(h, 200, {"ok": True, "file": str(f.relative_to(ENG_ROOT))}); return

    # /api/waivers/<book>  写保留白名单
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "waivers":
        book = parts[2]
        data = read_body(h)
        p = BOOKS / book / "canon" / "waivers.json"
        obj = jload(p, {"items": []})
        obj["items"] = data.get("items", [])
        obj["updated"] = datetime.now().isoformat(timespec="seconds")
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        send_json(h, 200, {"ok": True, "count": len(obj["items"])}); return

    # /api/memory/<book>  写全书记忆层（增/改/删条目）
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "memory":
        book = parts[2]
        data = read_body(h)
        p = BOOKS / book / "canon" / "memory.json"
        obj = jload(p, {"items": []})
        obj["items"] = data.get("items", [])
        obj["updated"] = datetime.now().isoformat(timespec="seconds")
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        # 审计
        audit_save(book, 0, "memory", "", "memory items=" + str(len(obj["items"])))
        send_json(h, 200, {"ok": True, "count": len(obj["items"])}); return

    # /api/foreshadow/<book>/write  新建悬念 / 升态确认（O3 自我迭代第2个优化点）
    # 原则：机器不自动改伏笔状态，只能写入"人确认"的结果；每次写前备份+审计。
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "foreshadow" and parts[3] == "write":
        book = parts[2]
        data = read_body(h)
        p = BOOKS / book / "canon" / "foreshadow.json"
        obj = jload(p, {"items": []})
        items = obj.setdefault("items", [])
        op = data.get("op", "")
        # 写前备份
        if p.is_file():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = ARCHIVE / book / f"foreshadow_{ts}.json"
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, bak)
        if op == "add":
            import re as _re3
            # 自增 ID：FS-001 ... 取现有最大 +1
            nums = [int(m.group(1)) for x in items if (m := _re3.search(r"FS-(\d+)", x.get("id", "")))]
            nid = f"FS-{max(nums, default=0)+1:03d}"
            fsid = data.get("id") or nid
            if any(x.get("id") == fsid for x in items):
                send_json(h, 400, {"ok": False, "error": "ID 已存在：" + fsid}); return
            item = {
                "id": fsid,
                "content": (data.get("content") or "").strip(),
                "type": data.get("type") or "identity_secret",
                "status": data.get("status") or "已规划",
                "planted_chapter": int(data.get("planted") or 0) or None,
                "planned_recover_chapter": int(data.get("recover")) if data.get("recover") else None,
                "recover_mode": data.get("recover_mode", ""),
                "wiki_state": data.get("wiki_state", "locked"),
                "notes": data.get("notes", ""),
                "info_gap": {"reader_known": data.get("reader_known", ""),
                             "author_answer": data.get("author_answer", ""),
                             "reveal_chapter": int(data.get("reveal")) if data.get("reveal") else None,
                             "source": "ui_created"},
            }
            if not item["content"]:
                send_json(h, 400, {"ok": False, "error": "content 不能为空"}); return
            items.append(item)
            obj["updated"] = datetime.now().isoformat(timespec="seconds")
            p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            audit_save(book, 0, "foreshadow", "", "add " + fsid)
            send_json(h, 200, {"ok": True, "id": fsid, "count": len(items)}); return
        if op == "status":
            fsid = data.get("id", "")
            target = next((x for x in items if x.get("id") == fsid), None)
            if not target:
                send_json(h, 404, {"ok": False, "error": "伏笔不存在：" + fsid}); return
            old = target.get("status", "")
            new = data.get("status", "")
            if not new:
                send_json(h, 400, {"ok": False, "error": "status 必填"}); return
            target["status"] = new
            if data.get("evidence"):
                target["confirm_evidence"] = data["evidence"][:200]  # 升态依据（正文行号/原句）
            obj["updated"] = datetime.now().isoformat(timespec="seconds")
            p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            audit_save(book, 0, "foreshadow", "", f"status {fsid}: {old}->{new}")
            # 反馈落盘（宪法铁律5：升态是人确认的决定）
            fbdir = ENG_ROOT / "05_审核台" / "feedback"
            fbdir.mkdir(parents=True, exist_ok=True)
            ft = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            (fbdir / f"{book}_伏笔_{fsid}_{ft}.md").write_text(
                f"# 伏笔升态确认 · {book}\n\n- 伏笔：{fsid}\n- 从：{old}\n- 到：{new}\n- 依据：{data.get('evidence','（人确认，未附正文证据）')}\n",
                encoding="utf-8", newline="\n")
            send_json(h, 200, {"ok": True, "id": fsid, "from": old, "to": new}); return
        send_json(h, 400, {"ok": False, "error": "op 只能是 add/status"}); return

    # /api/chapter/<book>/<n>/rollback  回滚工作稿
    if len(parts) == 5 and parts[0] == "api" and parts[1] == "chapter" and parts[4] == "rollback":
        book, n = parts[2], int(parts[3])
        data = read_body(h)
        if data.get("confirm") is not True:
            send_json(h, 400, {"ok": False, "error": "回滚需 confirm:true"}); return
        vid = data.get("version_id", "")
        src = ARCHIVE / book / vid
        if not src.is_file() or ".." in vid:
            send_json(h, 404, {"ok": False, "error": "版本不存在"}); return
        work = target_path(book, n, "work")
        bak = backup_current(book, n, work)  # 回滚前先备份当前
        shutil.copy2(src, work)
        new_md5 = md5_of(work)
        audit_save(book, n, "work", new_md5, "rollback from " + vid[:40])
        send_json(h, 200, {"ok": True, "md5": new_md5[:12], "backup_ref": str(bak.relative_to(ENG_ROOT)) if bak else None}); return

    # /api/gate/<book>/<n>  跑闸门
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "gate":
        book, n = parts[2], int(parts[3])
        env = None
        import os
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        cp = subprocess.run(
            [sys.executable, "-X", "utf8", str(GATE),
             "--book", book, "--chapter", str(n), "--no-prune"],
            cwd=str(ENG_ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env, timeout=180)
        # 找最新证据 json
        evdir = BOOKS / book / "evidence"
        evs = sorted(evdir.glob(f"*第{n:02d}章_*.json"), key=lambda x: x.stat().st_mtime) if evdir.is_dir() else []
        ev = jload(evs[-1]) if evs else {}
        rows = ev.get("rows", [])
        send_json(h, 200, {
            "ok": True, "exit": cp.returncode,
            "verdict": ev.get("verdict", "?"),
            "p0": sum(r.get("p0", 0) for r in rows),
            "p1": sum(r.get("p1", 0) for r in rows),
            "p2": sum(r.get("p2", 0) for r in rows),
            # 返回全部有问题的行（含 P2 提示），带上 check/status/tail 供前端"证据分层"展示
            "rows": [{k: r.get(k) for k in ("tool","check","status","p0","p1","p2","nonblocking","tail")}
                     for r in rows if r.get("p0",0) or r.get("p1",0) or r.get("p2",0)],
            "stdout_tail": cp.stdout[-800:] if not rows else "",
        }); return

    # /api/rewrite  选中段重写
    if p == "/api/rewrite":
        import ai_helper
        data = read_body(h)
        r = ai_helper.rewrite(
            data.get("selected", ""), data.get("instruction", ""),
            data.get("before", ""), data.get("after", ""),
            data.get("spine", ""), book=data.get("book", ""))
        send_json(h, 200, r); return

    # /api/continue  O9：四种定向续写（直接/回收伏笔/对手下一步/参考作品）
    # 防失忆：自动装配 memory_guard 的基线/禁重复/伏笔账，不靠 AI 自己记。
    if p == "/api/continue":
        import ai_helper
        data = read_body(h)
        tail = (data.get("tail") or "").strip()
        book = (data.get("book") or "").strip()
        chapter = int(data.get("chapter") or 1)
        intent = (data.get("intent") or "direct").strip()
        if not tail:
            send_json(h, 400, {"ok": False, "error": "tail（正文结尾）不能为空"}); return
        if not book:
            send_json(h, 400, {"ok": False, "error": "book 必填（不猜目标书）"}); return
        try:
            from prompting import get as _pget
            # 装配防失忆材料（失败不阻断，如实标缺）
            baseline = no_repeat = foreshadow = ""
            try:
                sys.path.insert(0, str(STATIC / "tools"))
                import memory_guard as mg
                g = mg.build(book, chapter)
                baseline = "\n".join(f"{b.get('who','')}：{b.get('identity','')}{b.get('condition','')}"
                                     for b in g.get("baseline", []))
                no_repeat = "\n".join(f"{n.get('who','')} 已知：{n.get('fact','')}"
                                      for n in g.get("no_repeat", []))
                foreshadow = "\n".join(
                    f"{f.get('id','')} [{f.get('state','')}] 读者已知：{f.get('reader_known','')}"
                    for f in g.get("foreshadow", []))
            except Exception:
                pass
            prompt = _pget("continue.directed").render(
                intent=intent, tail=tail[-1500:], baseline=baseline,
                no_repeat=no_repeat, foreshadow=foreshadow,
                reference=(data.get("reference") or "")[:1500])
            r = ai_helper.call([{"role": "system", "content": prompt}],
                               temperature=0.85, max_tokens=2000)
            if not r.get("ok"):
                send_json(h, 200, r); return
            text = r["text"].strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            # 落盘证据（复用资产草稿待审模式，2026-11-30 用户要能复盘生成质量）：
            # 生成结果存 98_归档/续写草稿待审/<book>/，不碰正文/真源。
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            pend = ENG_ROOT / "98_归档" / "续写草稿待审" / book
            pend.mkdir(parents=True, exist_ok=True)
            df = pend / f"ch{chapter:02d}_{intent}_{ts}.md"
            df.write_text(f"# 续写草稿 · 第{chapter}章 · 意图={intent}\n\n"
                          f"> 防失忆装配：基线{len(baseline)}字/禁重复{len(no_repeat)}字/伏笔{len(foreshadow)}字\n"
                          f"> 输入结尾：{tail[-120:]}\n\n---\n\n{text}\n",
                          encoding="utf-8", newline="\n")
            idx = pend / "_索引.json"
            lst = jload(idx, [])
            lst.append({"intent": intent, "chapter": chapter, "file": df.name,
                        "created": ts, "bytes": len(text.encode("utf-8")),
                        "guard": {"baseline": len(baseline), "no_repeat": len(no_repeat),
                                  "foreshadow": len(foreshadow)}})
            idx.write_text(json.dumps(lst, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            audit_save(book, chapter, "continue_draft", "", f"gen {intent} -> {df.name}")
            send_json(h, 200, {"ok": True, "text": text, "intent": intent,
                               "latency": r.get("latency"), "file": df.name,
                               "guard": {"baseline": len(baseline), "no_repeat": len(no_repeat),
                                         "foreshadow": len(foreshadow)}})
        except Exception as e:
            send_json(h, 200, {"ok": False, "error": str(e)[:300]}); return

    # /api/chat  AI对话
    if p == "/api/chat":
        import ai_helper
        data = read_body(h)
        r = ai_helper.chat(data.get("question", ""), data.get("chapter_text", ""))
        send_json(h, 200, r); return

    # /api/gen_title  生成书名候选（建书弹窗）
    if p == "/api/gen_title":
        import ai_helper
        data = read_body(h)
        r = ai_helper.gen_title(data.get("brief", ""), data.get("genre", ""), data.get("benchmark", ""))
        send_json(h, 200, r); return

    # /api/gen_intro  生成简介候选（建书弹窗）
    if p == "/api/gen_intro":
        import ai_helper
        data = read_body(h)
        r = ai_helper.gen_intro(data.get("brief", ""), data.get("genre", ""))
        send_json(h, 200, r); return

    # /api/review  AI审稿（马良模板：分三类/附原句/不打分）
    # 2026-11-28：返回结构化 items，供前端在正文精确高亮
    if p == "/api/review":
        import ai_helper
        data = read_body(h)
        chapter_text = data.get("chapter_text", "")
        r = ai_helper.review(chapter_text)
        if r.get("ok") and r.get("text"):
            import re as _re
            items = []
            for line in r["text"].split("\n"):
                line = line.strip()
                if "|" not in line:
                    continue
                cells = [c.strip() for c in line.split("|")]
                if len(cells) < 3:
                    continue
                cat_raw, quote, basis = cells[0], cells[1], cells[2]
                sugg = cells[3] if len(cells) > 3 else ""
                # 分类归一：0=明确冲突 1=需确认 2=建议
                if "明确" in cat_raw or "冲突" in cat_raw:
                    ci, cat = 0, "明确冲突"
                elif "确认" in cat_raw or "疑点" in cat_raw:
                    ci, cat = 1, "需作者确认"
                else:
                    ci, cat = 2, "表达建议"
                # 主原句（去掉中英文引号包壳，取最像正文的一段）
                q = quote.strip()
                # 反复剥壳：模型常套多层引号/书名号
                for _ in range(3):
                    q2 = q.strip().strip("「」『』“”‘’\"'《》<>")
                    if q2 == q: break
                    q = q2
                # 相关原文：从依据里抽所有引号内的句子（中英文引号都认）
                related = [s.strip() for s in _re.findall(r"(?:「|\"|“)([^」\"”]{6,80})(?:」|\"|”)", basis)]
                # 校验原句是否真在正文里（没找到就标记，前端不硬高亮）
                in_text = bool(q) and q in chapter_text
                # 若整句没命中，尝试用前 20 字定位
                anchor = q[:20] if q else ""
                anchor_in = bool(anchor) and anchor in chapter_text
                items.append({
                    "idx": len(items), "cat": cat, "cat_i": ci,
                    "quote": q, "basis": basis, "suggest": sugg,
                    "related": related, "in_text": in_text or anchor_in,
                })
            r["items"] = items
        send_json(h, 200, r); return

    # /api/asset_draft/<book>   N2：agent 生成资产草稿 → 存待审区（人不确认不写真源）
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "asset_draft":
        book = parts[2]
        data = read_body(h)
        kind = (data.get("kind") or "").strip()
        brief = (data.get("brief") or "").strip()
        # 组装上游上下文：按类型取相关资产
        bd = BOOKS / book
        ctx_parts = []
        def _grab(rel, limit=4000):
            p = bd / rel
            if p.is_file():
                ctx_parts.append(f"--- {rel} ---\n" + p.read_text(encoding="utf-8", errors="replace")[:limit])
        if kind == "zhanggang":
            n = int(data.get("chapter") or 1)
            # 控制上下文规模（过大导致 AI 超时/连接断）：每份只取关键段
            _grab(f"outlines/01_大纲与规划/细纲_第{n:02d}章.md", 2500)
            _grab("outlines/01_大纲与规划/卷纲_第1卷.md", 1200)
            _grab("canon/口径表.md", 1200)
        elif kind == "character":
            _grab("outlines/01_大纲与规划/世界观设定.md", 3000)
            _grab("canon/characters.json", 3000)
        elif kind == "foreshadow":
            _grab("canon/foreshadow.json", 3000)
            _grab("outlines/01_大纲与规划/卷弧_第1卷.md", 2000)
        elif kind == "world":
            _grab("outlines/01_大纲与规划/世界观设定.md", 5000)
        elif kind == "xigang":
            n = int(data.get("chapter") or 1)
            _grab(f"outlines/01_大纲与规划/细纲_第{n:02d}章.md", 3000)
            _grab("outlines/01_大纲与规划/卷纲_第1卷.md", 2000)
            _grab("canon/口径表.md", 2000)
        context = "\n\n".join(ctx_parts)
        # ★ 地基第二块：所有 AI 生成都进任务系统（有运行记录、能看到进度、失败能查）
        sys.path.insert(0, str(STATIC))
        import tasks.store as _ts
        _ts.init_db()
        tid = _ts.create_task(
            "asset_draft", book=book,
            chapter=int(data.get("chapter") or 0) or None,
            title=f"生成{kind}草稿",
            input_data={"kind": kind, "brief": brief[:200],
                        "context_bytes": len(context.encode("utf-8"))},
        )
        _ts.start_task(tid)
        _ts.update_progress(tid, 0.15, "已组装上游材料")
        _ts.log_event(tid, "context", f"上游材料 {len(context.encode('utf-8'))} 字节")
        try:
            import ai_helper
            _ts.update_progress(tid, 0.3, "调用模型生成中")
            r = ai_helper.gen_asset_draft(kind, context, brief)
        except Exception as e:
            _ts.finish_task(tid, "failed", error=f"AI 调用失败：{e}")
            send_json(h, 500, {"ok": False, "error": f"AI 调用失败：{e}", "task_id": tid}); return
        if not r.get("ok"):
            _ts.finish_task(tid, "failed", error=str(r.get("error", ""))[:500])
            send_json(h, 500, {**r, "task_id": tid}); return
        draft = r.get("text", "")
        _ts.update_progress(tid, 0.8, f"已生成 {len(draft)} 字，写入待审区")
        # 存待审区（98_归档/资产草稿待审/<book>/）
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        pend = ENG_ROOT / "98_归档" / "资产草稿待审" / book
        pend.mkdir(parents=True, exist_ok=True)
        df = pend / f"{kind}_{ts}.md"
        df.write_text(draft, encoding="utf-8", newline="\n")
        # 同时留一份"待审清单"索引
        idx = pend / "_索引.json"
        lst = jload(idx, [])
        lst.append({"kind": kind, "file": df.name, "chapter": data.get("chapter"),
                    "created": ts, "bytes": len(draft.encode('utf-8'))})
        idx.write_text(json.dumps(lst, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        audit_save(book, int(data.get("chapter") or 0), "asset_draft", "", f"gen {kind} -> {df.name}")
        _ts.finish_task(tid, "succeeded",
                        result={"file": df.name, "bytes": len(draft.encode("utf-8"))})
        try:
            rel_out = str(df.relative_to(ENG_ROOT))
        except ValueError:
            rel_out = df.name
        send_json(h, 200, {"ok": True, "kind": kind, "file": rel_out,
                              "task_id": tid,
                              "text": draft, "bytes": len(draft.encode('utf-8'))}); return

    # /api/asset_drafts/<book>  列出待审草稿
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "asset_drafts":
        book = parts[2]
        pend = ENG_ROOT / "98_归档" / "资产草稿待审" / book
        lst = jload(pend / "_索引.json", []) if pend.is_dir() else []
        out = []
        for it in lst:
            f = pend / it["file"]
            if f.is_file():
                out.append({**it, "preview": f.read_text(encoding="utf-8", errors="replace")[:300]})
        send_json(h, 200, {"ok": True, "drafts": out}); return

    # /api/edittext/<book>  编辑资产文本文件（章纲卡/细纲/世界观等 md）
    # 安全边界：只允许 outlines/ materials/ bible/ canon/ 下的 .md/.txt；写前备份 + 审计。
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "edittext":
        book = parts[2]
        data = read_body(h)
        if not isinstance(data, dict):
            send_json(h, 400, {"ok": False, "error": "请求体必须是 JSON 对象"}); return
        rel = (data.get("rel") or "").strip().replace("\\", "/")
        text = data.get("text")
        if not rel or text is None:
            send_json(h, 400, {"ok": False, "error": "rel 与 text 必填"}); return
        if Path(rel).suffix.lower() not in (".md", ".txt", ".json"):
            send_json(h, 400, {"ok": False, "error": "只允许 .md/.txt/.json"}); return
        bd = (BOOKS / book).resolve()
        tgt = (bd / rel).resolve()
        # ★ 安全边界：必须在 resolve 之后判断，否则 "outlines/../evil.md" 能绕过前缀检查
        if bd not in tgt.parents:
            send_json(h, 400, {"ok": False, "error": "路径越界"}); return
        try:
            rel_resolved = tgt.relative_to(bd).as_posix()
        except ValueError:
            send_json(h, 400, {"ok": False, "error": "路径越界"}); return
        ALLOWED_PREFIX = ("outlines/", "materials/", "bible/", "canon/")
        if not rel_resolved.startswith(ALLOWED_PREFIX):
            send_json(h, 400, {"ok": False,
                      "error": "只允许编辑 outlines/ materials/ bible/ canon/ 下的文本"}); return
        rel = rel_resolved
        old = ""
        if tgt.is_file():
            old = tgt.read_text(encoding="utf-8", errors="replace")
            # 写前备份
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = ARCHIVE / book / "文本编辑" / f"{tgt.stem}.{ts}{tgt.suffix}"
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tgt, bak)
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tgt.write_text(text, encoding="utf-8", newline="\n")
        # 读回验证（铁律：写盘必读回）
        back = tgt.read_text(encoding="utf-8", errors="replace")
        if back != text:
            send_json(h, 500, {"ok": False, "error": "写入后读回不一致，可能被占用"}); return
        audit_save(book, 0, "edittext", md5_of(tgt),
                   f"edit {rel} ({len(old)}→{len(text)} 字)")
        send_json(h, 200, {"ok": True, "rel": rel,
                              "before_bytes": len(old.encode("utf-8")),
                              "after_bytes": len(back.encode("utf-8"))}); return

    # /api/asset_adopt/<book>   确认采纳：把草稿写进真源（备份+审计）
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "asset_adopt":
        book = parts[2]
        data = read_body(h)
        fname = data.get("file") or ""
        target_rel = data.get("target") or ""
        pend = ENG_ROOT / "98_归档" / "资产草稿待审" / book
        src = pend / Path(fname).name
        if not src.is_file():
            send_json(h, 404, {"ok": False, "error": "草稿不存在：" + fname}); return
        bd = BOOKS / book
        tgt = (bd / target_rel).resolve()
        if not target_rel or bd.resolve() not in tgt.parents:
            send_json(h, 400, {"ok": False, "error": "目标路径非法"}); return
        # 备份现有目标
        if tgt.is_file():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = ARCHIVE / book / (tgt.name.replace(".md", "") + f"_{ts}.md")
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tgt, bak)
        tgt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, tgt)
        audit_save(book, 0, "asset", target_rel, f"adopt {src.name}")
        send_json(h, 200, {"ok": True, "target": target_rel,
                              "bytes": tgt.stat().st_size}); return

    # /api/style  文风特征检查（照马良：真人基准带 + 超标倍数 + 逐段样本）
    if p == "/api/style":
        data = read_body(h)
        text = data.get("text", "")
        if not text and data.get("n"):
            f = chapter_path(data.get("book", ""), int(data["n"]))
            text = f.read_text(encoding="utf-8") if f else ""
        sys.path.insert(0, str(STATIC / "tools"))
        import style_check
        send_json(h, 200, style_check.check(text)); return

    # /api/book/create  建书（真正落盘：目录结构 + 最小 canon）
    if p == "/api/book/create":
        data = read_body(h)
        # O16 幂等键：网络重试/重复提交回放首次结果，不重复建书。
        idem = (data.get("idempotency_key") or "").strip()
        hit = check_idempotent(idem)
        if hit is not None:
            send_json(h, 200, dict(hit, idempotent_replay=True)); return
        title = (data.get("title") or "").strip()
        if not title:
            send_json(h, 400, {"ok": False, "error": "标题不能为空"}); return
        bd = BOOKS / title
        if bd.exists():
            send_json(h, 409, {"ok": False, "error": f"《{title}》已存在"}); return
        try:
            # O19（2026-11-30）：按宪法一次建全目录，新书建出来即可跑 gate/memory_extract。
            # 目录口径取自现有两本书（我在南梁写死法/除名碑）的真实结构，不是凭空设计。
            for d in ("chapters", "canon", "bible", "dna", "evidence",
                      "evidence_archive", "materials", "档案",
                      "outlines/00_元数据", "outlines/01_大纲与规划"):
                (bd / d).mkdir(parents=True)
            # 宪法口径：book.json 唯一真源在 outlines/00_元数据/（memory_guard.py 也是这么读的）。
            # 旧版写根目录 book.json 是错的（双口径），这里纠正：只写一处。
            meta = {"name": title, "genre": data.get("genre") or "",
                    "genres": data.get("genres") or [],
                    "one_line_idea": (data.get("desc") or "").strip(),
                    "description": (data.get("desc") or "").strip(),
                    "created": datetime.now().isoformat(timespec="seconds"),
                    "phase": "setup",
                    "settings": {"volume_count": 6, "chapters_per_volume": 125,
                                 "word_min": 2600, "word_max": 3100},
                    "volume_count": 6, "chapters_per_volume": 125,
                    "pending_decisions": []}
            meta_p = bd / "outlines" / "00_元数据" / "book.json"
            with open(meta_p, "w", encoding="utf-8", newline="\n") as fp:
                json.dump(meta, fp, ensure_ascii=False, indent=1)
            with open(bd / "canon" / "characters.json", "w", encoding="utf-8", newline="\n") as fp:
                json.dump({"characters": []}, fp, ensure_ascii=False, indent=1)
            with open(bd / "canon" / "foreshadow.json", "w", encoding="utf-8", newline="\n") as fp:
                json.dump({"book_id": title, "items": []}, fp, ensure_ascii=False, indent=1)
            with open(bd / "canon" / "character_state.json", "w", encoding="utf-8", newline="\n") as fp:
                json.dump({"book": title, "characters": {}}, fp, ensure_ascii=False, indent=1)
            kj = (f"# 规则单一来源 · 《{title}》口径表\n\n"
                  "> 权威度：本文件 > 细纲 > 正文。正文与本表冲突，改正文。\n\n"
                  "## 一、期限口径\n\n| 事件 | 权威值 | 折日 | 出处/说明 |\n|---|---|---|---|\n| （待填） | | | |\n\n"
                  "## 二、羁押/状态口径\n\n| 章 | 主角状态 | 地点 | 过渡事件 |\n|---|---|---|---|\n| 1 | | | |\n\n"
                  "## 三、账目口径\n\n| 项 | 权威值 | 出处 |\n|---|---|---|\n| | | |\n\n"
                  "## 四、人物在场口径\n\n| 人 | 身份 | 关键约束 |\n|---|---|---|\n| | | |\n")
            with open(bd / "canon" / "口径表.md", "w", encoding="utf-8", newline="\n") as fp:
                fp.write(kj)
            result = {"ok": True, "book": title, "path": str(bd)}
            remember_idempotent(idem, result)   # O16：记录供重复提交回放
            send_json(h, 200, result); return
        except Exception as e:
            send_json(h, 500, {"ok": False, "error": str(e)[:300]}); return

    # /api/fill_card  角色卡 AI 补全（喂口径表，出候选不落 canon）
    if p == "/api/fill_card":
        data = read_body(h)
        name = (data.get("name") or "").strip()
        need = (data.get("need") or "").strip()
        if not name or not need:
            send_json(h, 400, {"ok": False, "error": "name 与 need 必填"}); return
        sys.path.insert(0, str(STATIC / "tools"))
        import fill_character as fc
        book = (data.get("book") or "").strip()
        known = fc.existing_character(name, book)
        prompt = fc.build_prompt(name, need, known, book)
        r = fc.call(prompt)
        if not r.get("ok"):
            send_json(h, 200, {"ok": False, "error": r.get("error")}); return
        card = fc.parse_json(r["text"])
        if not card:
            send_json(h, 200, {"ok": False, "error": "JSON 解析失败",
                                  "raw": r["text"][:500]}); return
        # 立刻跑事实校验
        import verify_card as vc
        kf = vc.load_koujing_facts()
        issues = vc.verify(card, kf)
        send_json(h, 200, {"ok": True, "name": name, "card": card,
                              "issues": issues, "latency": r.get("latency"),
                              "known_fields": list(known.keys())}); return

    # /api/card_adopt  采纳角色卡候选到 canon/characters.json（人确认后写，带审计）
    if p == "/api/card_adopt":
        data = read_body(h)
        name = (data.get("name") or "").strip()
        card = data.get("card") or {}
        if not name or not card:
            send_json(h, 400, {"ok": False, "error": "name/card 必填"}); return
        book = (data.get("book") or "").strip()
        if not book:  # 系统独立性：写操作不猜目标书，缺 book 直接拒绝
            send_json(h, 400, {"ok": False, "error": "book 必填（不可猜目标书）"}); return
        pj = BOOKS / book / "canon" / "characters.json"
        obj = jload(pj, {"characters": []})
        if pj.is_file():   # 写前备份到宪法目录
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            bak = ARCHIVE / book / f"characters_{ts}.json"
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pj, bak)
        found = None
        for c in obj.get("characters", []):
            if c.get("id") == name:
                found = c; break
        if not found:
            found = {"id": name, "static": {}}
            obj.setdefault("characters", []).append(found)
        st = found.setdefault("static", {})
        added = []
        for k, v in card.items():
            if k not in st or not st[k]:   # 不覆盖已有值
                st[k] = v; added.append(k)
        pj.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        audit_save(book, 0, "card", "", f"adopt {name}: {','.join(added)}")
        send_json(h, 200, {"ok": True, "name": name, "added": added,
                              "file": str(pj.relative_to(ENG_ROOT))}); return

    # /api/character/<book>/<name>/save  编辑设定卡写回（O2，人改才写，备份+审计）
    if len(parts) == 5 and parts[0] == "api" and parts[1] == "character" and parts[4] == "save":
        book, name = parts[2], parts[3]
        data = read_body(h)
        pj = BOOKS / book / "canon" / "characters.json"
        obj = jload(pj, {"characters": []})
        found = next((x for x in obj.get("characters", []) if x.get("id") == name), None)
        if not found:
            send_json(h, 404, {"ok": False, "error": "角色不存在：" + name}); return
        if pj.is_file():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = ARCHIVE / book / f"characters_{ts}.json"
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pj, bak)
        changed = []
        # 顶层可编辑字段
        for k in ("voice", "tier", "span", "trigger", "wiki_state", "debut"):
            if k in data and str(found.get(k, "")) != str(data[k]):
                found[k] = data[k]; changed.append(k)
        # C89（2026-11-30 用户拍板）：对AI隐藏 / 按卷渐进开放。
        # 布尔和数字要保类型（不能用 str 比较，否则 True 和 "True" 会被当不同）。
        if "hiddenFromAi" in data:
            nv = bool(data["hiddenFromAi"])
            if bool(found.get("hiddenFromAi", False)) != nv:
                found["hiddenFromAi"] = nv; changed.append("hiddenFromAi")
        if "revealVolume" in data:
            raw = data["revealVolume"]
            nv = None if raw in (None, "", 0) else int(raw)
            if (found.get("revealVolume") or None) != nv:
                if nv is None:
                    found.pop("revealVolume", None)
                else:
                    found["revealVolume"] = nv
                changed.append("revealVolume")
        if "syntax_ban" in data and isinstance(data["syntax_ban"], list):
            found["syntax_ban"] = data["syntax_ban"]; changed.append("syntax_ban")
        # static 子对象字段
        st = found.setdefault("static", {})
        for k, v in (data.get("static") or {}).items():
            if str(st.get(k, "")) != str(v):
                st[k] = v; changed.append("static." + k)
        pj.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        audit_save(book, 0, "character", "", f"edit {name}: {','.join(changed)}")
        send_json(h, 200, {"ok": True, "name": name, "changed": changed}); return

    # /api/character/<book>/create  新建角色（O2，人建才写，备份+审计+防重名）
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "character" and parts[3] == "create":
        book = parts[2]
        data = read_body(h)
        name = (data.get("name") or "").strip()
        if not name:
            send_json(h, 400, {"ok": False, "error": "角色名不能为空"}); return
        pj = BOOKS / book / "canon" / "characters.json"
        obj = jload(pj, {"characters": []})
        if any(x.get("id") == name for x in obj.get("characters", [])):
            send_json(h, 400, {"ok": False, "error": "角色已存在：" + name}); return
        if pj.is_file():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = ARCHIVE / book / f"characters_{ts}.json"
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pj, bak)
        st = data.get("static") or {}
        _entry = {
            "id": name,
            "wiki_state": data.get("wiki_state") or "locked",
            "voice": data.get("voice", ""),
            "tier": data.get("tier", "C"),
            "span": data.get("span", ""),
            "syntax_ban": data.get("syntax_ban") or [],
            "trigger": data.get("trigger", ""),
            "debut": int(data.get("debut")) if data.get("debut") else None,
            "static": {k: v for k, v in st.items() if str(v).strip()},
            "source": "ui_created",
        }
        # C89：新建时就带上两个可见性字段
        if data.get("hiddenFromAi"):
            _entry["hiddenFromAi"] = True
        if data.get("revealVolume"):
            _entry["revealVolume"] = int(data["revealVolume"])
        obj.setdefault("characters", []).append(_entry)
        pj.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        audit_save(book, 0, "character", "", "create " + name)
        send_json(h, 200, {"ok": True, "name": name, "count": len(obj["characters"])}); return