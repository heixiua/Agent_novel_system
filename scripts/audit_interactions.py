#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DB-05 运行时交互审计（不是静态 onClick 扫描）。

对每个界面状态下每个可见控件实际点击一次，记录点击前/后的：
URL、可见文本、浮层/菜单/弹窗、表单值、按钮状态、编辑器排版样式、localStorage、
网络请求（含 4xx/5xx 响应体摘要）、console 错误、截图。

判定：
  PASS   至少一种可观察变化（DOM 文本/属性/面板、URL、dialog/menu、toast、
         网络 2xx 且 UI 更新、下载开始、文件/DB 变化）
  FAIL   无任何变化且不是 disabled
  ERROR  console 红色错误 / 未捕获 Promise / 5xx
  SKIP   disabled、破坏性/计费/上传等不自动点的控件（报告必须列未覆盖）
  REVIEW 出现 window.confirm/alert/prompt：headless 自动 dismiss，不能证明可用

用法（隔离环境）：
  backend\\.venv\\Scripts\\python.exe scripts\\audit_interactions.py ^
      --base http://127.0.0.1:5174 ^
      --user admin --password Audit#2026Pass ^
      --book-id <id> ^
      --out temp/20261208_audit ^
      --screens all

只写 out/ 目录；不修改业务代码。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeoutError

ROOT = Path(__file__).resolve().parents[1]
SEL = "button, [role='menuitem'], [role='tab'], a[href], .sidebar-tab, .lbtn, .tool-btn"

DANGER_RE = re.compile(
    r"删除|清空|^退出$|退出登录|^注销$|恢复|回滚|重置|卸载|移除|覆盖|改密|修改密码|格式化|初始化|彻底"
)
AI_RE = re.compile(
    r"^(开始生成|生成|重新生成|确认生成|执行|开始|去AI味|AI续写|AI改写|一键|自动生成|"
    r"抽取关系|同步到设定|生成大纲|拆解|润色|扩写)"
)
UPLOAD_RE = re.compile(r"选择文件|上传|导入文件")
EXTERNAL_RE = re.compile(r"^https?://", re.I)


def sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()[:12]


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def file_fingerprint(path: Path) -> dict:
    if not path.is_file():
        return {"path": str(path), "missing": True}
    st = path.stat()
    return {
        "path": str(path),
        "bytes": st.st_size,
        "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:16],
    }


SNAPSHOT_JS = r"""
() => {
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const txt = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const overlays = [...document.querySelectorAll(
    '[role="dialog"],[role="menu"],[role="alertdialog"],.menu-pop,.dlg,.ph-pop,.ctx-menu'
  )].filter(vis).map((el) => {
    const r = el.getBoundingClientRect();
    return [
      el.getAttribute('role') || (el.className || '').toString().split(' ')[0],
      Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height),
      txt(el).slice(0, 100),
    ].join('|');
  }).sort();
  const toast = [...document.querySelectorAll(
    '[role="status"],.toast,.ph-toast,[class*="toast"]'
  )].filter(vis).map(txt).join('|');
  const form = [...document.querySelectorAll('input,textarea,[contenteditable="true"]')]
    .map((el) => {
      const v = ('value' in el) ? String(el.value || '') : String(el.textContent || '');
      return (el.tagName + ':' + (el.id || el.getAttribute('name') || el.className || '')).slice(0, 60)
        + '=' + v.slice(0, 120);
    }).join('\n');
  const pressed = [...document.querySelectorAll('[aria-pressed],[data-on],[aria-selected]')]
    .map((el) => {
      const v = el.getAttribute('aria-pressed') ?? el.getAttribute('data-on') ?? el.getAttribute('aria-selected');
      return (txt(el) || el.getAttribute('aria-label') || el.tagName).slice(0, 30) + ':' + v;
    }).sort().join('|');
  const editor = document.querySelector('textarea.prose-read, textarea, [contenteditable="true"]');
  let editorStyle = '';
  if (editor) {
    const cs = getComputedStyle(editor);
    const r = editor.getBoundingClientRect();
    editorStyle = [cs.fontSize, cs.lineHeight, cs.letterSpacing, cs.textIndent,
                   Math.round(r.width), Math.round(r.height)].join('|');
  }
  const rootEl = document.querySelector('.moan-ui') || document.body;
  const root = (rootEl.className || '') + '#' + (rootEl.getAttribute('style') || '') +
    '#' + (document.querySelector('[data-immersive]')?.getAttribute('data-immersive') || '');
  const store = {};
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k === 'novel.token') { store[k] = '<token>'; continue; }
    store[k] = String(localStorage.getItem(k)).slice(0, 200);
  }
  const bodyText = (document.body.innerText || '');
  const layout = [...document.querySelectorAll('button,a[href],[role="tab"],[role="menuitem"]')]
    .filter(vis).map((el) => {
      const r = el.getBoundingClientRect();
      return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height),
              txt(el).slice(0, 16)].join(',');
    }).sort().join('|');
  return {
    url: location.pathname + location.search + location.hash,
    title: document.title,
    textHash: '',
    textLen: bodyText.length,
    textSample: bodyText.replace(/\s+/g, ' ').trim().slice(0, 300),
    overlays,
    overlaySig: overlays.join('||'),
    menuItems: [...document.querySelectorAll('[role="menuitem"]')].filter(vis).length,
    toast,
    form,
    formSig: '',
    pressed,
    layout,
    layoutSig: '',
    editorStyle,
    root,
    rootSig: '',
    storage: '',
    scrollW: document.documentElement.scrollWidth,
    scrollC: document.documentElement.clientWidth,
    scrollH: document.documentElement.scrollHeight,
    scrollCH: document.documentElement.clientHeight,
    nodeCount: document.querySelectorAll('*').length,
  };
}
"""


def snapshot(page) -> dict:
    s = page.evaluate(SNAPSHOT_JS)
    s["textHash"] = sha(norm(page.evaluate("() => document.body.innerText || ''")))
    s["formSig"] = sha(s["form"])
    s["storage"] = sha(s["storage"])
    s["rootSig"] = sha(s["root"])
    s["layoutSig"] = sha(s["layout"])
    return s


ENUM_JS = r"""
(scopeSel) => {
  const SEL = "button, [role='menuitem'], [role='tab'], a[href], .sidebar-tab, .lbtn, .tool-btn";
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const root = scopeSel ? document.querySelector(scopeSel) : document;
  if (!root) return [];
  const out = [];
  root.querySelectorAll(SEL).forEach((el) => {
    el.removeAttribute('data-audit-id');
    if (!vis(el)) return;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const text = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '')
      .replace(/\s+/g, ' ').trim().slice(0, 60);
    const idx = out.length;
    out.push({
      idx,
      tag: el.tagName,
      cls: (el.className || '').toString().slice(0, 120),
      text,
      title: (el.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 120),
      aria: (el.getAttribute('aria-label') || '').slice(0, 80),
      href: (el.getAttribute('href') || '').slice(0, 200),
      disabled: !!(el.disabled) || el.getAttribute('aria-disabled') === 'true',
      opacity: cs.opacity,
      x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
    });
    el.setAttribute('data-audit-id', String(idx));
  });
  return out;
}
"""


@dataclass
class Screen:
    name: str
    url: str
    steps: list[tuple[str, str]] = field(default_factory=list)
    severity: str = "P2"
    note: str = ""
    scope: str = ""  # 只枚举该容器内的控件（弹窗/菜单/主内容区）


SCREENS: list[Screen] = [
    Screen("books", "/", [], "P1", "书库首页"),
    Screen("ws_write", "/books/{book}", [], "P1", "写作模式"),
    Screen("ws_outline", "/books/{book}", [("click", '.sidebar-tab[title="章纲"]')], "P1", "章纲"),
    Screen("ws_assets", "/books/{book}", [("click", '.sidebar-tab[title="设定"]')], "P1", "设定"),
    Screen("ws_catalog", "/books/{book}", [("click", '.sidebar-tab[title="目录"]')], "P1", "目录"),
    Screen("ws_search", "/books/{book}", [("click", '.sidebar-tab[title="文档"]')], "P1", "文档"),
    Screen("ws_structure", "/books/{book}", [("click", 'button.mode-pill[aria-label="小说架构"]')], "P1", "小说架构"),
    Screen("ws_tasks", "/books/{book}", [("click", 'button.mode-pill[aria-label="任务"]')], "P1", "工作区任务"),
    Screen("ws_tools", "/books/{book}", [("click", 'button.mode-pill[aria-label="工具"]')],
           "P1", "创作小工具弹窗", '[role="dialog"]'),
    Screen("ws_mode_menu", "/books/{book}", [("click", 'button.mode-pill[aria-label="模式"]')],
           "P1", "模式下拉", ".menu-pop"),
    Screen("ws_focus", "/books/{book}", [
        ("click", 'button.mode-pill[aria-label="模式"]'),
        ("click", '.menu-pop [role="menuitem"]:has-text("极简打字")'),
    ], "P2", "极简打字"),
    Screen("settings", "/books/{book}", [("click", 'button[title="设置"]')],
           "P1", "设置面板", '[role="dialog"]'),
    Screen("backup", "/books/{book}", [("click", 'button[title^="备份"]')],
           "P1", "备份面板", '[role="dialog"]'),
    Screen("chat", "/books/{book}", [("click", 'button[title^="AI 会话"]')], "P1", "AI 会话"),
    Screen("inspector", "/books/{book}", [("click", 'button[title="装配快照"]')], "P2", "装配快照"),
    Screen("whole_archive", "/books/{book}", [("click", '.lbtn[title="全书档案"]')],
           "P1", "全书档案", ".dlg"),
    Screen("chapter_menu", "/books/{book}", [("click", 'button[aria-label="章节操作：第1章"]')],
           "P1", "章节菜单", ".ctx-menu"),
    Screen("volume_menu", "/books/{book}", [("click", 'button[aria-label="卷操作：第一卷"]')],
           "P1", "卷菜单", ".ctx-menu"),
    Screen("typography", "/books/{book}", [("click", 'button[aria-label="排版设置"]')],
           "P2", "排版面板", '[role="dialog"]'),
    Screen("style_check", "/books/{book}", [("click", 'button[title^="文风检查"]')],
           "P1", "文风检查", '[role="dialog"]'),
    Screen("review", "/books/{book}", [("click", 'button[title^="阅读复核"]')],
           "P1", "阅读复核", '[role="dialog"]'),
    Screen("new_asset_menu", "/books/{book}", [
        ("click", '.sidebar-tab[title="设定"]'),
        ("click", 'button.plus-btn'),
    ], "P1", "新建资产菜单", ".ctx-menu"),
    Screen("asset_card", "/books/{book}", [
        ("click", '.sidebar-tab[title="设定"]'),
        ("click", '.asset-row-main'),
    ], "P2", "资产卡", ".asset-card"),
    Screen("tasks_page", "/tasks", [], "P1", "任务页"),
]


def prepare(page, screen: Screen, base: str, book_id: str) -> None:
    url = base + screen.url.format(book=book_id)
    page.goto(url, wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(1200)
    for action, selector in screen.steps:
        if action != "click":
            continue
        loc = page.locator(selector).first
        loc.wait_for(state="visible", timeout=8000)
        loc.click(force=True, timeout=5000)
        page.wait_for_timeout(450)
    page.wait_for_timeout(150)
    # 弹窗/面板异步加载：等到 dialog 里不再显示「加载中…」（最多 6s，超时不阻塞审计）
    try:
        page.wait_for_function(
            """() => {
                const d = document.querySelector('[role="dialog"]');
                return !d || !(d.innerText || '').includes('加载中');
            }""",
            timeout=6000,
        )
    except Exception:
        pass


def classify(control: dict) -> tuple[str, str]:
    text = control["text"] or control["aria"] or control["title"]
    if control["disabled"]:
        return "SKIP", "disabled"
    if DANGER_RE.search(text):
        return "SKIP", "破坏性操作，自动审计只记录不点（测试书专项另测）"
    if AI_RE.search(text):
        return "SKIP", "AI 生成/计费动作，自动审计不点（核心路径专项另测）"
    if UPLOAD_RE.search(text):
        return "SKIP", "文件选择/上传，需真实文件对话框（未覆盖）"
    if control["href"] and EXTERNAL_RE.search(control["href"]):
        return "SKIP", "外链，未在审计环境打开"
    return "RUN", ""


def diff(before: dict, after: dict) -> list[str]:
    fields = {
        "url": "URL",
        "textHash": "可见文本",
        "overlaySig": "浮层/菜单/弹窗",
        "toast": "toast",
        "formSig": "输入框/正文",
        "pressed": "选中态/开关",
        "layoutSig": "控件布局（折叠/展开/显隐）",
        "editorStyle": "编辑器排版",
        "rootSig": "根节点样式/沉浸态",
        "storage": "localStorage",
        "scrollH": "页面高度",
        "nodeCount": "DOM 节点数",
    }
    return [label for key, label in fields.items() if before.get(key) != after.get(key)]


def summarize(s: dict) -> dict:
    keys = ["url", "textHash", "textLen", "overlaySig", "menuItems", "toast", "formSig",
            "pressed", "layoutSig", "editorStyle", "rootSig", "storage", "scrollW", "scrollC",
            "scrollH", "scrollCH", "nodeCount", "textSample"]
    out = {k: s.get(k) for k in keys}
    out["overlays"] = s.get("overlays", [])
    return out


def match_control(fresh: list[dict], want: dict) -> dict | None:
    """fresh 列表里找回同一个控件：href → 精确四元组 → 位置最近。"""
    href = want.get("href") or ""
    if href:
        hits = [c for c in fresh if c["href"] == href]
        if len(hits) == 1:
            return hits[0]
    for c in fresh:
        if (c["tag"] == want["tag"] and c["text"] == want["text"]
                and c["aria"] == want["aria"] and c["title"] == want["title"]):
            return c
    best = None
    best_d = 1e9
    for c in fresh:
        if c["tag"] != want["tag"]:
            continue
        d = abs(c["x"] - want["x"]) + abs(c["y"] - want["y"])
        if d < best_d:
            best, best_d = c, d
    return best if best_d <= 24 else None


class Auditor:
    def __init__(self, args):
        self.args = args
        self.base = args.base.rstrip("/")
        self.out = Path(args.out).resolve()
        self.artifacts = self.out / "artifacts"
        self.results: list[dict] = []
        self.console_all: list[str] = []
        self.http_all: list[str] = []
        self.dialogs: list[str] = []
        self.file_choosers = 0

    def login_and_state(self, browser) -> Path:
        state_path = self.out / "state.json"
        if state_path.is_file() and not self.args.relogin:
            return state_path
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                  accept_downloads=True)
        page = ctx.new_page()
        page.goto(self.base + "/login", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(400)
        if "/login" in page.url:
            page.fill("#username", self.args.user)
            page.fill("#password", self.args.password)
            page.click("button[type=submit]")
            page.wait_for_url(re.compile(r"/$|/books/"), timeout=15000)
        page.wait_for_timeout(700)
        ctx.storage_state(path=str(state_path))
        ctx.close()
        return state_path

    def run(self) -> None:
        self.artifacts.mkdir(parents=True, exist_ok=True)
        screens = SCREENS
        if self.args.screens and self.args.screens != "all":
            wanted = {s.strip() for s in self.args.screens.split(",")}
            screens = [s for s in SCREENS if s.name in wanted]
            missing = wanted - {s.name for s in screens}
            if missing:
                raise SystemExit(f"未知 screen: {sorted(missing)}")

        meta = {
            "started": datetime.now().isoformat(timespec="seconds"),
            "base": self.base,
            "user": self.args.user,
            "book_id": self.args.book_id,
            "viewport": self.args.viewport,
            "screens": [s.name for s in screens],
            "fingerprint": [
                file_fingerprint(ROOT / "frontend/src/features/workspace/WorkspacePage.tsx"),
                file_fingerprint(ROOT / "frontend/src/styles/index.css"),
                file_fingerprint(ROOT / "frontend/src/api/client.ts"),
                file_fingerprint(ROOT / "backend/server/routers/production.py"),
            ],
        }
        (self.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                            encoding="utf-8")

        w, h = [int(x) for x in self.args.viewport.lower().split("x")]
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not self.args.headed)
            state = self.login_and_state(browser)
            ctx = browser.new_context(viewport={"width": w, "height": h}, locale="zh-CN",
                                      accept_downloads=True, storage_state=str(state))
            ctx.add_init_script(
                "try{localStorage.removeItem('moan:leftWidth');"
                "localStorage.removeItem('novel.wordtip.closed')}catch(e){}"
            )
            page = ctx.new_page()
            page.set_default_timeout(8000)
            self.downloads: list[str] = []

            def on_console(msg):
                if msg.type == "error":
                    self.console_all.append(f"{msg.type}: {msg.text} @ {page.url}")

            def on_pageerror(err):
                self.console_all.append(f"PAGEERROR: {err} @ {page.url}")

            def on_response(resp):
                try:
                    if resp.status >= 400:
                        req = resp.request
                        try:
                            body = resp.text()[:300].replace("\n", " ")
                        except Exception:
                            body = "<unreadable>"
                        self.http_all.append(f"{req.method} {resp.url} -> {resp.status} | {body}")
                except Exception:
                    pass

            def on_dialog(d):
                self.dialogs.append(f"{d.type}: {d.message[:160]}")
                d.dismiss()

            def on_download(d):
                self.downloads.append(d.suggested_filename)
                try:
                    d.cancel()
                except Exception:
                    pass

            def on_filechooser(fc):
                self.file_choosers += 1
                try:
                    fc.set_files([])
                except Exception:
                    pass

            page.on("console", on_console)
            page.on("pageerror", on_pageerror)
            page.on("response", on_response)
            page.on("dialog", on_dialog)
            page.on("download", on_download)
            page.on("filechooser", on_filechooser)

            for screen in screens:
                self.run_screen(page, screen)

            ctx.close()
            browser.close()

        self.flush()
        counts = {}
        for r in self.results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        summary = {
            "finished": datetime.now().isoformat(timespec="seconds"),
            "total": len(self.results),
            "counts": counts,
            "screens": len(screens),
            "console_errors": len(self.console_all),
            "http_4xx_5xx": len(self.http_all),
        }
        (self.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))

    def flush(self) -> None:
        (self.out / "interactions.json").write_text(
            json.dumps(self.results, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.out / "console_errors.txt").write_text("\n".join(self.console_all), encoding="utf-8")
        (self.out / "http_errors.txt").write_text("\n".join(self.http_all), encoding="utf-8")

    def run_screen(self, page, screen: Screen) -> None:
        print(f"\n=== screen {screen.name} ===", flush=True)
        try:
            prepare(page, screen, self.base, self.args.book_id)
            controls = page.evaluate(ENUM_JS, screen.scope)
        except Exception as exc:
            self.results.append({
                "screen": screen.name, "status": "ERROR", "severity": "P1",
                "text": "<screen prepare>", "note": f"界面无法进入：{exc}",
                "screenshot_after": "",
            })
            print(f"  prepare failed: {exc}", flush=True)
            self.flush()
            return
        if self.args.limit:
            controls = controls[: self.args.limit]
        try:
            sd = self.artifacts / screen.name
            sd.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(sd / "_screen.jpg"), type="jpeg", quality=55)
        except Exception:
            pass
        print(f"  controls: {len(controls)}", flush=True)

        for c in controls:
            status, note = classify(c)
            entry = {
                "screen": screen.name,
                "index": c["idx"],
                "tag": c["tag"],
                "cls": c["cls"],
                "text": c["text"],
                "title": c["title"],
                "aria": c["aria"],
                "href": c["href"],
                "rect": [c["x"], c["y"], c["w"], c["h"]],
                "disabled": c["disabled"],
                "screen_note": screen.note,
                "screen_severity": screen.severity,
            }
            if status == "SKIP":
                entry.update({"status": "SKIP", "severity": "", "note": note,
                              "screenshot_after": ""})
                self.results.append(entry)
                print(f"  [SKIP] {c['text'][:30]} | {note}", flush=True)
                continue

            try:
                prepare(page, screen, self.base, self.args.book_id)
                fresh = page.evaluate(ENUM_JS, screen.scope)
                target = match_control(fresh, c)
                if target is None:
                    page.wait_for_timeout(900)
                    fresh = page.evaluate(ENUM_JS, screen.scope)
                    target = match_control(fresh, c)
                if target is None:
                    raise RuntimeError("控件在重新进入界面后消失（状态不稳定）")
                loc = page.locator(f'[data-audit-id="{target["idx"]}"]')
                active = (loc.get_attribute("data-on") == "true"
                          or loc.get_attribute("aria-pressed") == "true")
                if active and ("mode-pill" in c["cls"] or "sidebar-tab" in c["cls"]):
                    entry.update({"status": "SKIP", "severity": "",
                                  "note": "已处于激活态，点击保持激活（预期无变化）",
                                  "screenshot_after": ""})
                    self.results.append(entry)
                    print(f"  [SKIP] {c['text'][:30]} | 已激活", flush=True)
                    continue
                before = snapshot(page)
                shot_before = self.shot(page, screen, c, "before")
                n0c, n0h, n0d, n0dl, n0f = (len(self.console_all), len(self.http_all),
                                            len(self.dialogs), len(self.downloads),
                                            self.file_choosers)
                try:
                    loc.click(timeout=4000)
                except Exception:
                    loc.click(force=True, timeout=4000)
                page.wait_for_timeout(650)
                after = snapshot(page)
                changes = diff(before, after)
                if not changes:
                    page.wait_for_timeout(500)
                    after2 = snapshot(page)
                    changes = diff(before, after2)
                    after = after2
            except Exception as exc:
                entry.update({"status": "ERROR", "severity": "P1",
                              "note": f"点击失败：{type(exc).__name__}: {exc}",
                              "screenshot_after": ""})
                self.results.append(entry)
                print(f"  [ERROR] {c['text'][:30]} | click failed", flush=True)
                continue

            shot_after = self.shot(page, screen, c, "after")
            console = self.console_all[n0c:]
            http = self.http_all[n0h:]
            dialogs = self.dialogs[n0d:]
            downloads = self.downloads[n0dl:]
            filechoosers = self.file_choosers - n0f

            # 已在当前选中态/已展开的控件，点击后无变化是正确行为，不能记 FAIL。
            already = False
            why = ""
            m = re.search(r"本书位置\s*第\s*(\d+)", before.get("textSample") or "")
            cm = re.match(r"^0*(\d+)\s", c["text"] or "")
            if m and cm and int(m.group(1)) == int(cm.group(1)):
                already, why = True, "该章已是当前打开章，点击无变化符合预期"
            if "bg-active" in (c["cls"] or ""):
                already, why = True, "控件已处于激活态，点击无变化符合预期"
            if f"{c['text']}:true" in (before.get("pressed") or ""):
                already, why = True, "控件已处于选中态，点击无变化符合预期"

            status = "PASS"
            severity = ""
            note_parts = []
            if dialogs:
                status = "REVIEW"
                note_parts.append("出现原生 dialog，headless 自动 dismiss，需真实窗口复核")
            elif any(re.search(r"-> 5\d\d ", h) for h in http) or console:
                status = "ERROR"
                severity = "P1"
            elif filechoosers:
                status = "REVIEW"
                note_parts.append("触发文件选择对话框，未实际选文件")
            elif downloads:
                status = "PASS"
                note_parts.append(f"触发下载：{downloads[0]}")
            elif not changes:
                if "全屏" in (c["text"] or c["title"]):
                    status = "REVIEW"
                    note_parts.append("headless 浏览器下 requestFullscreen 无可见变化，需真实窗口复核")
                elif already:
                    status = "SKIP"
                    note_parts.append(why)
                else:
                    status = "FAIL"
                    severity = screen.severity
                    note_parts.append("点击后无可观察变化")
            else:
                note_parts.append("变化：" + "、".join(changes))
            if http:
                note_parts.append("HTTP：" + "；".join(h[:160] for h in http[:3]))
            if console:
                note_parts.append("console：" + "；".join(console[:2]))
            if filechoosers:
                note_parts.append("filechooser")

            entry.update({
                "status": status,
                "severity": severity,
                "note": " | ".join(note_parts),
                "changes": changes,
                "before": summarize(before),
                "after": summarize(after),
                "http": http,
                "console": console,
                "dialogs": dialogs,
                "downloads": downloads,
                "screenshot_before": shot_before,
                "screenshot_after": shot_after,
            })
            self.results.append(entry)
            print(f"  [{status}] {c['text'][:30]} | {'、'.join(changes) if changes else entry['note'][:60]}",
                  flush=True)
            if len(self.results) % 15 == 0:
                self.flush()

        self.flush()

    def shot(self, page, screen: Screen, c: dict, phase: str) -> str:
        d = self.artifacts / screen.name
        d.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", c["text"] or c["aria"] or c["tag"])[:30]
        name = f'{c["idx"]:03d}_{slug}_{phase}.jpg'
        path = d / name
        try:
            page.screenshot(path=str(path), type="jpeg", quality=60)
        except Exception:
            return ""
        return str(path.relative_to(self.out)).replace("\\", "/")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5174")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="Audit#2026Pass")
    ap.add_argument("--book-id", required=True)
    ap.add_argument("--out", default=str(ROOT / "temp/20261208_audit"))
    ap.add_argument("--screens", default="all")
    ap.add_argument("--viewport", default="1440x900")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--relogin", action="store_true")
    args = ap.parse_args()
    print(f"base={args.base} book={args.book_id} viewport={args.viewport}")
    Auditor(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())


