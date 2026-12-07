#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DB-05 核心路径 UI 专项：A3 AI 审稿三色/定位/不改正文；A2 续写→插入→保存→刷新一致。

只操作隔离后端 8771 + 指定前端（默认当前源码构建 5175），书用核心路径测试书。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def md5(t: str) -> str:
    return hashlib.md5(t.encode("utf-8")).hexdigest()


def login(page, base, user, pwd):
    page.goto(base + "/login", wait_until="domcontentloaded")
    page.wait_for_timeout(500)
    if "/login" not in page.url:
        return
    page.fill("#username", user)
    page.fill("#password", pwd)
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/$"), timeout=15000)
    page.wait_for_timeout(900)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ui", default="http://127.0.0.1:5175")
    ap.add_argument("--api", default="http://127.0.0.1:8771")
    ap.add_argument("--book-id", required=True)
    ap.add_argument("--out", default=str(ROOT / "temp/20261208_audit"))
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="Audit#2026Pass")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    art = out / "artifacts" / "core_ui"
    art.mkdir(parents=True, exist_ok=True)
    results = []

    tok = httpx.post(args.api + "/api/auth/login",
                     json={"username": args.user, "password": args.password}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    book = httpx.get(f"{args.api}/api/books/{args.book_id}", headers=h).json()["book"]
    root = Path(book["content_root"])
    ch = httpx.get(f"{args.api}/api/books/{args.book_id}/chapters/1", headers=h).json()["chapter"]
    fpath = root / ch["rel_path"]

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(20000)
        login(page, args.ui, args.user, args.password)
        page.goto(f"{args.ui}/books/{args.book_id}", wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        page.locator('.wb-aside button:has-text("走廊水声"), .wb-aside button:has-text("未命名")').first.click()
        page.wait_for_timeout(1000)
        ta = page.locator("textarea.prose-read").first
        text0 = ta.input_value()
        h0 = md5(text0)

        # ---------- A3 AI 审稿 ----------
        page.get_by_role("button", name="AI 审稿").click()
        dlg = page.locator('[role="dialog"][aria-label="AI 审稿"]')
        dlg.wait_for(state="visible", timeout=8000)
        page.screenshot(path=str(art / "review_open.jpg"), type="jpeg", quality=65)
        dlg.locator("button.btn-primary").click()
        try:
            page.wait_for_function(
                """() => {
                    const d = document.querySelector('[role="dialog"][aria-label="AI 审稿"]');
                    const b = d && [...d.querySelectorAll('button')].find(x => /全部\\s*\\d+/.test(x.innerText));
                    return !!b && parseInt(b.innerText.replace(/\\D/g,''), 10) > 0;
                }""", timeout=90000)
            items_ok = True
        except Exception:
            items_ok = False
        chip_texts = dlg.locator("button.chip").all_inner_texts()
        page.screenshot(path=str(art / "review_items.jpg"), type="jpeg", quality=65)
        sel = None
        if items_ok:
            item = dlg.locator(".dlg-body button").first
            item.click()
            page.wait_for_timeout(400)
            sel = ta.evaluate("el => ({start: el.selectionStart, end: el.selectionEnd, "
                              "sel: el.value.slice(el.selectionStart, el.selectionEnd)})")
            page.screenshot(path=str(art / "review_locate.jpg"), type="jpeg", quality=65)
        dlg.get_by_role("button", name="关闭").click()
        page.wait_for_timeout(500)
        text_after_review = ta.input_value()
        results.append({
            "key": "A3.review_ui", "status": "PASS" if items_ok and sel and text_after_review == text0 else "FAIL",
            "detail": {"chips": chip_texts, "items_ok": items_ok, "selection": sel,
                       "text_unchanged_ui": text_after_review == text0,
                       "text_hash_before": h0, "text_hash_after": md5(text_after_review)},
            "evidence": "artifacts/core_ui/review_items.jpg",
        })

        # ---------- A2 续写 → 插入 → 保存 → 刷新 ----------
        page.get_by_role("button", name="续写本章").click()
        panel = page.locator('.dlg:has-text("定向续写")')
        panel.wait_for(state="visible", timeout=8000)
        panel.locator("button.btn-primary").first.click()  # 生成候选
        try:
            panel.locator("input[name=continue-cand]").first.wait_for(state="attached", timeout=90000)
            cand_ok = True
        except Exception:
            cand_ok = False
        cand_text = ""
        if cand_ok:
            cand_text = panel.locator("label.cand-card .font-serif").first.inner_text()
            panel.locator("label.cand-card").first.click()
            panel.locator("button:has-text('插入选中到正文')").click()
            page.wait_for_timeout(800)
        page.screenshot(path=str(art / "continue_inserted.jpg"), type="jpeg", quality=65)
        text_inserted = ta.input_value()
        inserted_ok = bool(cand_text) and cand_text[:10] in text_inserted
        # 保存
        page.locator('button.btn-primary:has-text("保存")').first.click()
        try:
            page.wait_for_function(
                "() => [...document.querySelectorAll('button')].some(b => b.innerText.includes('已保存'))",
                timeout=20000)
            save_ok = True
        except Exception:
            save_ok = False
        page.wait_for_timeout(500)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        page.locator('.wb-aside button:has-text("走廊水声")').first.click()
        page.wait_for_timeout(900)
        text_reload = page.locator("textarea.prose-read").first.input_value()
        file_text = fpath.read_text(encoding="utf-8")
        results.append({
            "key": "A2.continue_ui_adopt", "status": "PASS" if cand_ok and inserted_ok and save_ok
            and text_reload == text_inserted and file_text == text_reload else "FAIL",
            "detail": {"candidates": cand_ok, "candidate_head": cand_text[:60],
                       "inserted_editor": inserted_ok, "save_button_saved": save_ok,
                       "reload_matches_editor": text_reload == text_inserted,
                       "file_matches_ui": file_text == text_reload,
                       "editor_len": len(text_inserted), "file_len": len(file_text)},
            "evidence": "artifacts/core_ui/continue_inserted.jpg",
        })
        ctx.close()
        b.close()

    for r in results:
        r["at"] = datetime.now().isoformat(timespec="seconds")
        print(f'[{r["status"]}] {r["key"]}: {json.dumps(r["detail"], ensure_ascii=False)[:400]}', flush=True)
    (out / "core_ui.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
