#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 05_审核台/review_server.py —— 人审封版台后端（只读正文+写反馈/确认）。

用户2026-11-22决定：所有章节封版必须人审。本服务是那道闸的操作界面。
  - 看：章节正文、gate证据、质检报告、pipeline状态
  - 写：对某章写反馈（→ 落 feedback 文件 → 调度器派作家改）
  - 确认：人审通过（→ 落 approved_<book>_第NN章_<md5>.json → seal 才能封版）

绝不直接改正文；正文只有作家通过 scheduler 写。

用法： python review_server.py [--port 8750]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"
FEEDBACK = HERE / "feedback"
STATE_FILE = ENGINE / "04_状态" / "pipeline.json"
CONFIG = ENGINE / "03_配置" / "books.json"


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default if default is not None else {}


def esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def md5_of(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def find_chapter(book_dir: Path, ch: int) -> Path | None:
    for sub in ("chapters", "chapters/定稿归档"):
        for suffix in ("", "_最终定稿"):
            p = book_dir / sub / f"第{ch:02d}章{suffix}.md"
            if p.is_file():
                return p
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, text):
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        cfg = jload(CONFIG, {})
        books = list(cfg.get("books", {}).keys())
        try:
            if path in ("/", "/index.html"):
                p = HERE / "review.html"
                self._html(p.read_text(encoding="utf-8") if p.exists() else "<h1>缺 review.html</h1>")
                return
            if path == "/api/books":
                self._json({"ok": True, "books": books})
                return
            if path == "/api/chapters":
                book = q.get("book", [books[0] if books else ""])[0]
                d = BOOKS / book / "chapters"
                chs = []
                if d.is_dir():
                    import re
                    for p in sorted(d.rglob("第*章*.md")):
                        m = re.search(r"第(\d+)章", p.name)
                        if m:
                            chs.append({"n": int(m.group(1)), "name": p.name,
                                        "final": "定稿归档" in str(p), "md5": md5_of(p)})
                seen = {}
                for c in sorted(chs, key=lambda x: x["n"]):
                    seen[c["n"]] = c  # 定稿优先覆盖
                st = jload(STATE_FILE, {}).get("chapters", {})
                for n, c in seen.items():
                    c["status"] = st.get(f"{book}::第{n}章", {}).get("status", "—")
                self._json({"ok": True, "chapters": list(seen.values())})
                return
            if path == "/api/chapter":
                book = q.get("book", [""])[0]
                ch = int(q.get("n", ["0"])[0])
                p = find_chapter(BOOKS / book, ch)
                if not p:
                    self._json({"ok": False, "error": "无此章"}, 404)
                    return
                text = p.read_text(encoding="utf-8")
                # 证据
                evdir = BOOKS / book / "evidence"
                evs = []
                if evdir.is_dir():
                    import re
                    for f in sorted(evdir.glob(f"*{ch:02d}*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:5]:
                        evs.append({"name": f.name, "text": f.read_text(encoding="utf-8")[:3000]})
                    for f in sorted(evdir.glob(f"qc_第{ch:02d}*.md"), key=lambda x: x.stat().st_mtime, reverse=True)[:3]:
                        evs.append({"name": f.name, "text": f.read_text(encoding="utf-8")[:4000]})
                feedbacks = [{"name": f.name, "text": f.read_text(encoding="utf-8")}
                             for f in sorted(FEEDBACK.glob(f"feedback_{book}_第{ch:02d}章_*.md"))]
                approvals = [{"name": f.name, "text": f.read_text(encoding="utf-8")}
                             for f in sorted(FEEDBACK.glob(f"approved_{book}_第{ch:02d}章_*.json"))]
                self._json({"ok": True, "n": ch, "text": text, "md5": md5_of(p),
                            "evidence": evs, "feedbacks": feedbacks, "approvals": approvals})
                return
            self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8", "replace")
        try:
            d = json.loads(raw) if raw else {}
            FEEDBACK.mkdir(parents=True, exist_ok=True)
            if path == "/api/feedback":
                book, ch, text = d.get("book", ""), int(d.get("n", 0)), d.get("text", "").strip()
                if not text:
                    self._json({"ok": False, "error": "反馈不能为空"}, 400)
                    return
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                f = FEEDBACK / f"feedback_{book}_第{ch:02d}章_{ts}.md"
                f.write_text(f"# 人审反馈 · {book} 第{ch}章\n\n{ts}\n\n{text}\n", encoding="utf-8")
                self._json({"ok": True, "file": f.name, "note": "反馈已落盘，调度器下轮会派作家按此改"})
                return
            if path == "/api/approve":
                book, ch, md5 = d.get("book", ""), int(d.get("n", 0)), d.get("md5", "")
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                f = FEEDBACK / f"approved_{book}_第{ch:02d}章_{md5[:8]}_{ts}.json"
                f.write_text(json.dumps({"confirmed": True, "book": book, "chapter": ch,
                                         "md5": md5, "reviewer": "用户", "at": ts},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
                self._json({"ok": True, "file": f.name, "note": "人审通过已记录，seal.py 现在可封版"})
                return
            self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8750)
    a = ap.parse_args()
    print(f"  人审封版台 → http://127.0.0.1:{a.port}")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
