# -*- coding: utf-8 -*-
"""小说工作台 · 后端骨架 v0.1（地基阶段）

只读写本地 novel_engine_local，不碰 Y 盘原件。
5 个 API：
  GET  /api/books                 书目列表
  GET  /api/book/<book>/chapters  章节列表
  GET  /api/chapter/<book>/<n>    读正文
  POST /api/chapter/<book>/<n>    存正文（写前备份）
  GET  /api/canon/<book>          资料树（canon 文件清单+摘要）
  POST /api/gate/<book>/<n>       跑闸门，返回 rows 问题清单

前端静态文件从 workbench/index.html 提供。
启动： python server.py [--port 8760]
"""
from __future__ import annotations
import argparse, json, shutil, subprocess, sys, hashlib, re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote

ROOT = Path(__file__).resolve().parent.parent            # Replicate_anything
ENG_ROOT = ROOT / "novel_engine_local"
BOOKS = ENG_ROOT / "02_书库"
GATE = ENG_ROOT / "01_引擎" / "gates" / "gate.py"
# 2026-11-29：备份/导出改到宪法目录（原 workbench/_backups 违规）
ARCHIVE = ENG_ROOT / "98_归档" / "工作稿备份"
EXPORT = ENG_ROOT / "98_归档" / "导出"
AUDIT = ENG_ROOT / "06_日志" / "save_audit.jsonl"
STATIC = Path(__file__).resolve().parent
ARCHIVE.mkdir(parents=True, exist_ok=True)
EXPORT.mkdir(parents=True, exist_ok=True)
AUDIT.parent.mkdir(parents=True, exist_ok=True)

def jload(p, default=None):
    try:
        # utf-8-sig 容错：Windows 工具（PowerShell Set-Content 等）常写 BOM
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except Exception:
        return default if default is not None else {}

def chapter_path(book, n):
    d = BOOKS / book / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        if (d / name).is_file():
            return d / name
    return None

def send_json(h, code, obj):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)

def read_body(h):
    n = int(h.headers.get("Content-Length", 0))
    if not n:
        return ""
    raw = h.rfile.read(n)
    # 容错：去掉 UTF-8 BOM（某些客户端/脚本会带），否则 json.loads 会拒
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")

# ===== 保存落盘闭环（2026-11-29）=====
def md5_of(p):
    return hashlib.md5(Path(p).read_bytes()).hexdigest().upper()

def target_path(book, n, target):
    """按保存目标算落盘路径。work=工作稿(宪法 chapters/)，final=定稿归档，export=导出副本。"""
    d = BOOKS / book / "chapters"
    if target == "final":
        return d / "定稿归档" / f"第{n:02d}章.md"
    if target == "export":
        return EXPORT / book / f"第{n:02d}章_导出_{datetime.now().strftime('%Y%m%d')}.md"
    return d / f"第{n:02d}章.md"   # work：统一收敛到工作稿，不用 _新稿.md（历史歧义）

def backup_current(book, n, f):
    """写前把当前文件备份到宪法目录 98_归档/工作稿备份/<书>/，返回备份路径。"""
    if not f.is_file():
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    h8 = md5_of(f)[:8]
    bak = ARCHIVE / book / f"第{n:02d}章_{ts}_{h8}.md"
    bak.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(f, bak)
    return bak

def audit_save(book, n, target, new_md5, note=""):
    """追加审计到 06_日志/save_audit.jsonl（只记元数据，不记正文）。"""
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "book": book,
           "chapter": n, "target": target, "md5": new_md5[:12], "note": note[:200]}
    with open(AUDIT, "a", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(rec, ensure_ascii=False) + "\n")

def resolve_chapter(book, n):
    """点开章节前查歧义：工作稿/定稿/额外(_新稿等)/警告。"""
    d = BOOKS / book / "chapters"
    work = d / f"第{n:02d}章.md"
    final = d / "定稿归档" / f"第{n:02d}章.md"
    extra = sorted(x.name for x in d.glob(f"第{n:02d}章*.md")
                   if x.name not in (f"第{n:02d}章.md",))
    return {"working": work.name if work.is_file() else None,
            "final": final.name if final.is_file() else None,
            "extra": extra,
            "warning": ("发现歧义文件：" + "、".join(extra) + "；当前编辑的是工作稿，如含未合并内容请先处理")
                       if extra else ""}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = unquote(urlparse(self.path).path)
        parts = [x for x in p.split("/") if x]

        # ★ 新架构：先交给 http.router 分发（按业务域拆好的 handler）
        # 未迁移的路由返回 False，继续走下面的旧逻辑，保证随时可回退。
        try:
            from urllib.parse import parse_qs
            from apiroutes.router import dispatch as _dispatch
            if _dispatch(self, parts, "GET", parse_qs(urlparse(self.path).query)):
                return
        except Exception as _e:
            import traceback; traceback.print_exc()

        if p in ("/mock1", "/mock2", "/mock3"):   # UI 三方向视觉稿
            name = {"/mock1": "v1-suzhi.html", "/mock2": "v2-gexian.html", "/mock3": "v3-fushi.html"}[p]
            f = STATIC / "_ui_refs" / "mock" / name
            if not f.is_file():
                self.send_error(404, name + " missing"); return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return

        if p == "/mock":   # UI 首轮 mock 预览（独立文件，不碰正式 index.html）
            f = STATIC / "ui-mock.html"
            if not f.is_file():
                self.send_error(404, "ui-mock.html missing"); return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return

        if p == "/" or p == "/index.html":
            f = STATIC / "index.html"
            if not f.is_file():
                self.send_error(404, "index.html missing"); return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return

        if p == "/api/books":
            books = [d.name for d in BOOKS.iterdir() if d.is_dir()]
            send_json(self, 200, {"books": books}); return

        # /api/book/<book>/chapters
        # 按章号去重：同名章有 第03章.md / 第03章_新稿.md 等多个文件时，
        # 只显示 chapter_path() 真正会打开的那一个（与点开正文一致），不再出现两个第3章。
        # 字数用汉字数（[\u4e00-\u9fff]，与闸门/状态栏口径一致），不显示文件大小字节数。
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "book" and parts[3] == "chapters":
            book = parts[2]
            d = BOOKS / book / "chapters"
            chs = []
            if d.is_dir():
                import re as _re
                seen = {}
                for f in sorted(d.glob("第*章*.md")):
                    m = _re.search(r"第(\d+)章", f.name)
                    if not m:
                        continue
                    n = int(m.group(1))
                    if n not in seen:
                        seen[n] = f
                for n in sorted(seen):
                    f = chapter_path(book, n) or seen[n]   # 用真正会打开的文件
                    text = f.read_text(encoding="utf-8", errors="replace")
                    words = len(_re.findall(r"[\u4e00-\u9fff]", text))
                    chs.append({"n": n, "file": f.name, "words": words})
            send_json(self, 200, {"chapters": chs}); return

        # /api/chapter/<book>/<n>/resolve  查歧义（GET）
        if len(parts) == 5 and parts[0] == "api" and parts[1] == "chapter" and parts[4] == "resolve":
            send_json(self, 200, resolve_chapter(parts[2], int(parts[3]))); return

        # /api/chapter/<book>/<n>/versions  版本列表（GET）
        if len(parts) == 5 and parts[0] == "api" and parts[1] == "chapter" and parts[4] == "versions":
            book, n = parts[2], int(parts[3])
            versions = []
            for p_ in sorted((ARCHIVE / book).glob(f"第{n:02d}章_*.md")):
                versions.append({"id": p_.name, "target": "work", "ts": p_.stem,
                                 "md5": md5_of(p_)[:12], "bytes": p_.stat().st_size,
                                 "path": str(p_.relative_to(ENG_ROOT))})
            fp_ = BOOKS / book / "chapters" / "定稿归档" / f"第{n:02d}章.md"
            if fp_.is_file():
                versions.append({"id": "final", "target": "final", "ts": "定稿",
                                 "md5": md5_of(fp_)[:12], "bytes": fp_.stat().st_size,
                                 "path": str(fp_.relative_to(ENG_ROOT))})
            send_json(self, 200, {"versions": versions}); return

        # /api/chapter/<book>/<n>
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "chapter":
            book, n = parts[2], int(parts[3])
            f = chapter_path(book, n)
            if not f:
                send_json(self, 404, {"error": "chapter not found"}); return
            send_json(self, 200, {"book": book, "n": n, "file": f.name,
                                  "md5": hashlib.md5(f.read_bytes()).hexdigest().upper()[:12],
                                  "text": f.read_text(encoding="utf-8")}); return

        # /api/canon/<book>
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "canon":
            book = parts[2]
            d = BOOKS / book / "canon"
            files = []
            if d.is_dir():
                for f in sorted(d.iterdir()):
                    if f.is_file():
                        files.append({"name": f.name, "bytes": f.stat().st_size,
                                      "kind": f.suffix.lstrip(".") or "md"})
            send_json(self, 200, {"canon": files}); return

        # /api/archive/<book>  故事档案（角色状态/伏笔/时间线）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "archive":
            book = parts[2]
            cd = BOOKS / book / "canon"
            cs = jload(cd / "character_state.json", {})
            fs = jload(cd / "foreshadow.json", {})
            cc = jload(cd / "chapter_continuity.json", {})
            # 角色：每人取最新一条状态
            chars = []
            for name, entries in (cs.get("characters") or {}).items():
                latest = entries[-1] if isinstance(entries, list) and entries else {}
                chars.append({"name": name,
                              "chapter": latest.get("chapter"),
                              "knows": (latest.get("state") or {}).get("knows", [])[:8],
                              "unknown": (latest.get("state") or {}).get("unknown", [])[:5],
                              "hiding": (latest.get("state") or {}).get("hiding", [])[:5]})
            # 伏笔：三模型/三态/info_gap 全字段（2026-11-29 扩展，之前只4字段）
            fores = []
            for x in (fs.get("items") or []):
                ig = x.get("info_gap") or {}
                fores.append({
                    "id": x.get("id"), "content": (x.get("content") or "")[:120],
                    "type": x.get("type"), "status": x.get("status"),
                    "planted": x.get("planted_chapter"),
                    "recover": x.get("planned_recover_chapter"),
                    "recover_mode": x.get("recover_mode", ""),
                    "wiki_state": x.get("wiki_state", ""),
                    "reader_known": (ig.get("reader_known") or "")[:80],
                    "author_answer": (ig.get("author_answer") or "")[:80],
                    "reveal": ig.get("reveal_chapter"),
                })
            # 时间线：从 _void_chapters 或 chapters 取 date/summary
            timeline = []
            src = cc.get("_void_chapters") or cc.get("chapters") or {}
            for ch, info in sorted(src.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
                timeline.append({"ch": ch, "date": info.get("date", ""),
                                 "summary": (info.get("summary") or "")[:100]})
            # 按章事实账：档案/第NN章.md（2026-11-29 纳入，之前工作台完全没读）
            dossiers = []
            dd = BOOKS / book / "档案"
            if dd.is_dir():
                import re as _re2
                for f in sorted(dd.glob("第*章*.md")):
                    m = _re2.search(r"第(\d+)章", f.name)
                    if m:
                        dossiers.append({"ch": int(m.group(1)), "file": f.name,
                                         "rel": f"档案/{f.name}", "bytes": f.stat().st_size})
            send_json(self, 200, {"characters": chars, "foreshadow": fores,
                                  "timeline": timeline, "dossiers": dossiers}); return

        # /api/waivers/<book>  保留/否决白名单（读）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "waivers":
            send_json(self, 200, {"ok": True, "waivers": jload(BOOKS / parts[2] / "canon" / "waivers.json", {"items": []})}); return

        # /api/memory/<book>  全书记忆层（读）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "memory":
            send_json(self, 200, {"ok": True, "memory": jload(BOOKS / parts[2] / "canon" / "memory.json", {"items": []})}); return

        # /api/character/<book>/<name>  单角色完整卡（O2 设定编辑器读）
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "character":
            book, name = parts[2], parts[3]
            d = jload(BOOKS / book / "canon" / "characters.json", {"characters": []})
            c = next((x for x in d.get("characters", []) if x.get("id") == name), None)
            if not c:
                send_json(self, 404, {"ok": False, "error": "角色不存在：" + name}); return
            send_json(self, 200, {"ok": True, "character": c}); return

        # /api/memory-guard/<book>/<n>  生成前硬约束 + 数据地基告警（O7：把脚本告警接进 UI）
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "memory-guard":
            book, n = parts[2], int(parts[3])
            sys.path.insert(0, str(STATIC / "tools"))
            try:
                import memory_guard as mg
                r = mg.build(book, n)
                send_json(self, 200, {"ok": True, "gaps": r.get("gaps", []),
                                      "stats": r.get("stats", {}),
                                      "baseline": r.get("baseline", []),
                                      "no_repeat": r.get("no_repeat", [])})
            except Exception as e:
                send_json(self, 200, {"ok": False, "error": str(e)[:200]}); return
            return

        # /api/context-assemble/<book>/<n>  P10：写第N章到底喂了AI什么（装配快照可视化）
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "context-assemble":
            book, n = parts[2], int(parts[3])
            sys.path.insert(0, str(STATIC / "tools"))
            try:
                import context_assemble as ca
                r = ca.assemble(book, n)
                # 正文可能很大，UI 默认只展示分项摘要；正文按需另取（?full=1）
                from urllib.parse import urlparse as _up, parse_qs as _pq
                full = "1" in _pq(_up(self.path).query).get("full", [""])
                if not full:
                    r = dict(r); r.pop("context", None)
                send_json(self, 200, r)
            except Exception as e:
                send_json(self, 200, {"ok": False, "error": str(e)[:200]}); return
            return

        # /api/dossier/<book>/<n>  单章事实账正文
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "dossier":
            book, n = parts[2], int(parts[3])
            p = BOOKS / book / "档案" / f"第{n:02d}章.md"
            if not p.is_file():
                send_json(self, 404, {"ok": False, "error": "无该章档案"}); return
            send_json(self, 200, {"ok": True, "text": p.read_text(encoding="utf-8")}); return

        # /api/outlines/<book>  大纲/卷纲/章纲（从 outlines/ 读，返回列表；带 ?file= 返回内容）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "outlines":
            book = parts[2]
            od = BOOKS / book / "outlines"
            files = []
            for f in sorted(od.rglob("*.md")):
                files.append({"name": f.name, "rel": f.relative_to(od).as_posix(),
                              "bytes": f.stat().st_size})
            # M2：章纲卡列表（马良式三级结构用：全局大纲→卷纲→章纲卡按章）
            cards = []
            cd = od / "02_章纲卡"
            if cd.is_dir():
                import re as _re
                for f in sorted(cd.glob("第*章.md")):
                    m = _re.search(r"第(\d+)章", f.name)
                    n = int(m.group(1)) if m else 0
                    # 抓首行标题与是否含场景拍/伏笔（给前端显示结构完整度）
                    try:
                        txt = f.read_text(encoding="utf-8", errors="replace")
                    except Exception:
                        txt = ""
                    # 对标马良章纲条目：悬念/转折/伏笔摘要（从元数据段抽，抽不到标待定）
                    import re as _r2
                    # 只从"## 六、元数据"那一行取，避免匹配到正文里"转折 (turn)"之类说明
                    meta_line = _r2.search(r"字数[^\n]*悬念\s*([^\s｜|，,]+)[^\n]*", txt)
                    susp = meta_line.group(1) if meta_line else "待定"
                    turn_m = _r2.search(r"转折\s*([^\s｜|，,]+)", meta_line.group(0)) if meta_line else None
                    turn = turn_m.group(1) if turn_m else "待定"
                    fids = _r2.findall(r"(FS-\d+)", txt)
                    # 对标马良：每拍字数预算（如"一、堂上（约 600 字）"），汇总显示。
                    # 我们章纲卡目前没写预算，解析为空即如实标"未标预算"，不臆造。
                    beats = _r2.findall(r"[一二三四五六七八九十]+、[^\n（(]*[（(]\s*约?\s*(\d+)\s*字", txt)
                    cards.append({
                        "n": n, "rel": f.relative_to(od).as_posix(), "name": f.name,
                        "bytes": f.stat().st_size,
                        "has_scenes": "场景拍" in txt,
                        "has_rules": "硬规则" in txt or "给写手" in txt,
                        "has_foreshadow": "伏笔" in txt,
                        "suspense": susp, "turn": turn,
                        "beat_budgets": [int(x) for x in beats],
                        "foreshadow_ids": sorted(set(fids))[:6],
                    })
            qs = urlparse(self.path).query
            if qs:
                from urllib.parse import parse_qs
                rel = parse_qs(qs).get("file", [""])[0]
                target = od / rel
                # 防目录穿越：必须在 od 内
                if rel and target.is_file() and od.resolve() in target.resolve().parents:
                    send_json(self, 200, {"ok": True, "name": target.name,
                                          "text": target.read_text(encoding="utf-8", errors="replace")})
                    return
            send_json(self, 200, {"ok": True, "files": files, "cards": cards}); return

        # /api/canonfile/<book>?file=xxx.json  看 canon 结构化真源内容（N1 资产可见化）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "canonfile":
            book = parts[2]
            from urllib.parse import parse_qs
            fn = parse_qs(urlparse(self.path).query).get("file", [""])[0]
            cd = (BOOKS / book / "canon").resolve()
            tgt = (cd / fn).resolve()
            if fn and tgt.is_file() and cd in tgt.parents:
                try:
                    obj = json.loads(tgt.read_text(encoding="utf-8"))
                    send_json(self, 200, {"ok": True, "name": tgt.name,
                                          "text": json.dumps(obj, ensure_ascii=False, indent=1)})
                except Exception:
                    send_json(self, 200, {"ok": True, "name": tgt.name,
                                          "text": tgt.read_text(encoding="utf-8", errors="replace")})
                return
            send_json(self, 404, {"ok": False, "error": "文件不存在"}); return

        # /api/people/<book>  人物结构化视图（不是原始JSON转储）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "people":
            book = parts[2]
            f = BOOKS / book / "canon" / "characters.json"
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception:
                send_json(self, 404, {"ok": False, "error": "characters.json 读不到"}); return
            out = []
            for c in d.get("characters", []):
                st = c.get("static") or {}
                out.append({
                    "id": c.get("id"),
                    "tier": c.get("tier"),
                    "span": c.get("span"),
                    "debut": c.get("debut"),
                    "voice": c.get("voice"),
                    "syntax_ban": c.get("syntax_ban") or [],
                    "trigger": c.get("trigger"),
                    "wiki_state": c.get("wiki_state"),
                    "core_desire": st.get("core_desire"),
                    "bottom_line": st.get("bottom_line") or st.get("baseline"),
                    "fear": st.get("core_fear") or st.get("fear"),
                    "decision": st.get("decision_mode") or st.get("decision"),
                    "hidden_from_ai": c.get("hiddenFromAi"),
                    "reveal_volume": c.get("revealVolume"),
                })
            send_json(self, 200, {"ok": True, "count": len(out), "items": out}); return

        # /api/foreshadows/<book>  伏笔结构化视图
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "foreshadows":
            book = parts[2]
            f = BOOKS / book / "canon" / "foreshadow.json"
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception:
                send_json(self, 404, {"ok": False, "error": "foreshadow.json 读不到"}); return
            out = []
            for it in d.get("items", []):
                ig = it.get("info_gap") or {}
                out.append({
                    "id": it.get("id"), "type": it.get("type"),
                    "content": it.get("content"),
                    "planted": it.get("planted_chapter"),
                    "recover": it.get("planned_recover_chapter"),
                    "status": it.get("status"),
                    "reader_known": ig.get("reader_known"),
                    "author_answer": ig.get("author_answer"),
                })
            send_json(self, 200, {"ok": True, "count": len(out), "items": out}); return

        # /api/readfile/<book>?rel=<book根相对路径>  通用只读（N1：资产面板点开看全文，任意资产目录）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "readfile":
            book = parts[2]
            from urllib.parse import parse_qs
            rel = parse_qs(urlparse(self.path).query).get("rel", [""])[0]
            bd = (BOOKS / book).resolve()
            tgt = (bd / rel).resolve()
            # 兼容两种口径：book根相对（outlines/xx）与 outlines目录相对（xx）
            if not (rel and tgt.is_file() and bd in tgt.parents):
                alt = (bd / "outlines" / rel).resolve()
                if rel and alt.is_file() and bd in alt.parents:
                    tgt = alt
            if rel and tgt.is_file() and bd in tgt.parents:
                send_json(self, 200, {"ok": True, "name": tgt.name,
                                      "text": tgt.read_text(encoding="utf-8", errors="replace")}); return
            send_json(self, 404, {"ok": False, "error": "文件不存在或路径非法：" + rel}); return

        # /api/tasks  任务与运行记录（地基第二块：长任务不再黑盒）
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "tasks":
            sys.path.insert(0, str(STATIC))
            try:
                import importlib
                import tasks.store as _tstore
                importlib.reload(_tstore)
                _tstore.init_db()
            except Exception as e:
                send_json(self, 500, {"ok": False, "error": f"tasks 模块加载失败：{e}"}); return
            from urllib.parse import parse_qs
            qs = parse_qs(urlparse(self.path).query)
            # /api/tasks/<id>/events
            if len(parts) == 4 and parts[3] == "events":
                tid = parts[2]
                send_json(self, 200, {"ok": True, "events": _tstore.get_events(tid)}); return
            # /api/tasks/<id>/resume  断点续跑（POST）
            if len(parts) == 4 and parts[3] == "resume":
                tid = parts[2]
                try:
                    nid = _tstore.resume_task(tid)
                    send_json(self, 200, {"ok": True, "new_task": nid,
                                          "chain": _tstore.resume_chain(nid)}); return
                except ValueError as e:
                    send_json(self, 400, {"ok": False, "error": str(e)}); return
            # /api/tasks/<id>/retry  重跑（POST）
            if len(parts) == 4 and parts[3] == "retry":
                tid = parts[2]
                try:
                    nid = _tstore.retry_task(tid)
                    send_json(self, 200, {"ok": True, "new_task": nid,
                                          "chain": _tstore.resume_chain(nid)}); return
                except ValueError as e:
                    send_json(self, 400, {"ok": False, "error": str(e)}); return
            # /api/tasks/<id>/chain  续跑链（GET）
            if len(parts) == 4 and parts[3] == "chain":
                send_json(self, 200, {"ok": True,
                                      "chain": _tstore.resume_chain(parts[2])}); return
            # /api/tasks/<id>
            if len(parts) == 3:
                t = _tstore.get_task(parts[2])
                if not t:
                    send_json(self, 404, {"ok": False, "error": "任务不存在"}); return
                send_json(self, 200, {"ok": True, "task": t,
                                      "events": _tstore.get_events(parts[2], 200)}); return
            # /api/tasks  列表 + 统计
            state = (qs.get("state") or [None])[0]
            book = (qs.get("book") or [None])[0]
            kind = (qs.get("kind") or [None])[0]
            limit = int((qs.get("limit") or ["50"])[0])
            send_json(self, 200, {"ok": True,
                                  "stats": _tstore.stats(),
                                  "tasks": _tstore.list_tasks(state=state, book=book,
                                                              kind=kind, limit=limit)}); return

        # /api/timeline/<book>  时间线检查（N5：抓日期/时辰/纪年矛盾——能判的那部分逻辑）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "timeline":
            book = parts[2]
            sys.path.insert(0, str(STATIC / "tools"))
            try:
                import importlib, timeline as tlmod
                importlib.reload(tlmod)
                r = tlmod.analyze(book, None)
                send_json(self, 200, r)
            except Exception as e:
                send_json(self, 500, {"ok": False, "error": f"时间线检查失败：{e}"})
            return

        # /api/gate_status/<book>   每章最新闸门状态（N3：章节行检测完成度 + 状态栏诊断）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "gate_status":
            book = parts[2]
            evd = BOOKS / book / "evidence"
            status = {}
            if evd.is_dir():
                for f in evd.glob("*第*章_*.json"):
                    mm = re.search(r"第(\d+)章", f.name)
                    if not mm:
                        continue
                    n = int(mm.group(1))
                    try:
                        d = json.loads(f.read_text(encoding="utf-8"))
                        # 实测字段：effective_p1 / p2_gate / p2_over / verdict / exit
                        status[n] = {"p0": d.get("p0", 0),
                                     "p1": d.get("effective_p1", d.get("p1")),
                                     "p2": d.get("p2_gate", d.get("p2")),
                                     "verdict": d.get("verdict"),
                                     "exit": d.get("exit"),
                                     "mtime": f.stat().st_mtime,
                                     "file": f.name}
                    except Exception:
                        continue
            # 只保留每章最新
            latest = {}
            for n, v in status.items():
                if n not in latest or v["mtime"] > latest[n]["mtime"]:
                    latest[n] = v
            out = [{"n": n, "p0": v.get("p0"), "p1": v.get("p1"), "p2": v.get("p2"),
                    "verdict": v.get("verdict"), "exit": v.get("exit"),
                    "when": datetime.fromtimestamp(v["mtime"]).strftime("%m-%d %H:%M"),
                    "file": v["file"]} for n, v in sorted(latest.items())]
            send_json(self, 200, {"ok": True, "chapters": out}); return

        # /api/asset_drafts/<book>  列出待审草稿（GET；POST 段也有一份供兼容）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "asset_drafts":
            book = parts[2]
            pend = ENG_ROOT / "98_归档" / "资产草稿待审" / book
            lst = jload(pend / "_索引.json", []) if pend.is_dir() else []
            out = []
            for it in lst:
                f = pend / it.get("file", "")
                if f.is_file():
                    out.append({**it, "preview": f.read_text(encoding="utf-8", errors="replace")[:300]})
            send_json(self, 200, {"ok": True, "drafts": out}); return

        # /api/assets/<book>  作品资产总览（N1：让用户在界面看见系统手上有哪些资产）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "assets":
            book = parts[2]
            bd = BOOKS / book
            if not bd.is_dir():
                send_json(self, 404, {"ok": False, "error": "书不存在：" + book}); return

            def _scan(sub, patterns, label, kind="md"):
                """扫一个资产类：返回文件数、总字节、最近修改、代表文件。"""
                d = bd / sub
                items = []
                if d.is_dir():
                    for f in sorted(d.rglob("*")):
                        if not f.is_file():
                            continue
                        if patterns and not any(re.search(p, f.name) for p in patterns):
                            continue
                        st = f.stat()
                        items.append({"name": f.name,
                                      "rel": f.relative_to(bd).as_posix(),
                                      "bytes": st.st_size,
                                      "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")})
                total = sum(i["bytes"] for i in items)
                latest = max((i["mtime"] for i in items), default="")
                return {"label": label, "sub": sub, "count": len(items),
                        "bytes": total, "latest": latest, "items": items[:60]}

            assets = [
                _scan("outlines/01_大纲与规划", [r"世界观"], "世界观设定"),
                _scan("outlines/01_大纲与规划", [r"总纲"], "总纲"),
                _scan("outlines/01_大纲与规划", [r"卷纲"], "卷纲"),
                _scan("outlines/01_大纲与规划", [r"卷弧"], "卷弧"),
                _scan("outlines/01_大纲与规划", [r"细纲"], "细纲（逐章）"),
                _scan("outlines/02_章纲卡", [], "章纲卡（写手指令）"),
                _scan("bible", [], "写作知识/风格范式"),
                _scan("dna", [], "DNA（技法蒸馏）"),
                _scan("materials/考据卡", [], "考据卡"),
                _scan("materials/史实卡", [], "史实卡"),
                _scan("档案", [], "逐章档案（事实账）"),
            ]
            # canon 里的结构化真源（json）
            canon = []
            cd = bd / "canon"
            if cd.is_dir():
                for f in sorted(cd.glob("*.json")):
                    st = f.stat()
                    try:
                        d = json.loads(f.read_text(encoding="utf-8"))
                        if f.name == "characters.json":
                            n = len(d.get("characters", []))
                        elif f.name == "foreshadow.json":
                            n = len(d.get("items", []))
                        elif f.name == "memory.json":
                            n = len(d.get("memory", {}).get("items", []))
                        elif f.name == "chapter_continuity.json":
                            n = len(d.get("chapters", {}))
                        else:
                            n = None
                    except Exception:
                        n = None
                    canon.append({"name": f.name, "rel": f"canon/{f.name}",
                                  "bytes": st.st_size, "count": n,
                                  "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")})

            # 正文章节
            chs = []
            chd = bd / "chapters"
            if chd.is_dir():
                for f in sorted(chd.glob("第*章.md")):
                    st = f.stat()
                    chs.append({"name": f.name, "bytes": st.st_size,
                                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")})

            missing = [a["label"] for a in assets if a["count"] == 0]
            send_json(self, 200, {"ok": True, "book": book, "assets": assets,
                                  "canon": canon, "chapters": chs, "missing": missing})
            return

        # /api/foreshadow/<book>?at=N  悬念时间线（四色预警 + 读者已知/作者答案缺口）
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "foreshadow":
            book = parts[2]
            at = 1
            qs = urlparse(self.path).query
            if qs:
                from urllib.parse import parse_qs
                at = int(parse_qs(qs).get("at", ["1"])[0])
            sys.path.insert(0, str(STATIC / "tools"))
            import foreshadow_timeline
            send_json(self, 200, foreshadow_timeline.build(book, at)); return

        send_json(self, 404, {"error": "unknown route", "path": p})

    def do_POST(self):
        p = unquote(urlparse(self.path).path)
        parts = [x for x in p.split("/") if x]

        # ★ 新架构：先交给 http.router 分发
        try:
            from urllib.parse import parse_qs
            from apiroutes.router import dispatch as _dispatch
            if _dispatch(self, parts, "POST", parse_qs(urlparse(self.path).query)):
                return
        except Exception as _e:
            import traceback; traceback.print_exc()

        # AI/资产/角色相关 POST 路由 → 已迁到 apiroutes/ai_assets.py（由 router.dispatch 处理）

        send_json(self, 404, {"error": "unknown route", "path": p})

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8760)
    a = ap.parse_args()
    print(f"小说工作台后端 http://127.0.0.1:{a.port}")
    print(f"数据目录: {ENG_ROOT}")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
