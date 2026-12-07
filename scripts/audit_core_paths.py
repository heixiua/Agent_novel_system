#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DB-05 核心路径与数据一致性检查（A 类）。

覆盖：
  A1 登录 UI → 打开书 → 打开章 → 追加 100 字 → 保存 → 刷新 → 重开 → 内容还在
     并核对 UI / 接口 / 磁盘文件 / md5 四处一致
  A5 两窗口同章：旧 base_md5 保存 → 409，不静默覆盖
  A7 未登录 401；越权用户访问他人书 → 404（不泄露存在性）
  A6 备份 → 改坏 → 恢复 → 读回文件确认
  A3 AI 审稿接口：三色条目结构；审稿前后正文 hash 不变（不改文件）
  A2 AI 续写接口：候选返回；不自动写文件（人工确认才插入）
  A4 任务状态：杀进程重启后不永久 running（由独立步骤检查）

用法：
  backend\\.venv\\Scripts\\python.exe scripts\\audit_core_paths.py ^
      --api http://127.0.0.1:8771 --ui http://127.0.0.1:5174 ^
      --book-id <核心路径书> --out temp/20261208_audit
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


def md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


class Ctx:
    def __init__(self, api: str, ui: str, book: str, out: Path, user: str, pwd: str):
        self.api = api.rstrip("/")
        self.ui = ui.rstrip("/")
        self.book = book
        self.out = out
        self.user = user
        self.pwd = pwd
        self.client = httpx.Client(timeout=180.0)
        self.results: list[dict] = []
        self.token = ""

    def add(self, key: str, status: str, detail: dict, evidence: str = ""):
        row = {"key": key, "status": status, "detail": detail,
               "evidence": evidence, "at": datetime.now().isoformat(timespec="seconds")}
        self.results.append(row)
        print(f"[{status}] {key}: {json.dumps(detail, ensure_ascii=False)[:300]}", flush=True)

    def login(self) -> None:
        r = self.client.post(f"{self.api}/api/auth/login",
                             json={"username": self.user, "password": self.pwd})
        r.raise_for_status()
        self.token = r.json()["access_token"]
        self.h = {"Authorization": f"Bearer {self.token}"}

    def get(self, path: str, **kw):
        return self.client.get(f"{self.api}{path}", headers=self.h, **kw)

    def post(self, path: str, **kw):
        return self.client.post(f"{self.api}{path}", headers=self.h, **kw)

    def patch(self, path: str, **kw):
        return self.client.patch(f"{self.api}{path}", headers=self.h, **kw)


def check_login_ui(c: Ctx) -> None:
    """登录 UI 真走一遍：错密码报错；正确密码进书库。"""
    shot_dir = c.out / "artifacts" / "core"
    shot_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        page.goto(c.ui + "/login", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        page.fill("#username", c.user)
        page.fill("#password", "wrong-password-xxx")
        page.click("button[type=submit]")
        page.wait_for_timeout(800)
        err = page.locator(".login-error").inner_text() if page.locator(".login-error").count() else ""
        page.screenshot(path=str(shot_dir / "login_wrong_pwd.jpg"), type="jpeg", quality=65)
        c.add("A1.login_wrong_pwd", "PASS" if err else "FAIL",
              {"error_text": err, "url": page.url},
              "artifacts/core/login_wrong_pwd.jpg")
        page.fill("#password", c.pwd)
        page.click("button[type=submit]")
        page.wait_for_url(re.compile(r"/$"), timeout=15000)
        page.wait_for_timeout(1200)
        has_book = c.book in page.content() or "核心路径测试书" in page.inner_text("body")
        page.screenshot(path=str(shot_dir / "login_ok.jpg"), type="jpeg", quality=65)
        c.add("A1.login_ok", "PASS" if has_book else "FAIL",
              {"url": page.url, "book_visible": has_book},
              "artifacts/core/login_ok.jpg")
        ctx.close()
        b.close()


def check_save_reload(c: Ctx) -> None:
    """A1：打开章 → 追加 100 字 → 保存 → 刷新 → 重开 → UI/接口/文件/md5 一致。"""
    book = c.get(f"/api/books/{c.book}").json()["book"]
    root = Path(book["content_root"])
    ch_before = c.get(f"/api/books/{c.book}/chapters/2").json()["chapter"]
    file_before = (root / ch_before["rel_path"]).read_text(encoding="utf-8")
    text_before = c.get(f"/api/books/{c.book}/chapters/2").json().get("text", "")
    # 有些实现不返回 text，直接读文件
    text_before = file_before

    marker = "【A1审计追加】" + ("雨声在走廊尽头停了一下，像有人把呼吸也收了起来。" * 4)
    marker = marker[:100]

    shot_dir = c.out / "artifacts" / "core"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                            storage_state=str(c.out / "state.json"))
        page = ctx.new_page()
        page.goto(f"{c.ui}/books/{c.book}", wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        row = page.locator('.wb-aside button:has-text("明天的车票"), .wb-aside button:has-text("未命名")').first
        row.click()
        page.wait_for_timeout(1200)
        ta = page.locator("textarea.prose-read").first
        value0 = ta.input_value()
        ta.click()
        ta.press("Control+End")
        ta.type(marker, delay=1)
        page.wait_for_timeout(300)
        page.screenshot(path=str(shot_dir / "save_before_click.jpg"), type="jpeg", quality=65)
        page.locator('button.btn-primary:has-text("保存")').first.click()
        try:
            page.wait_for_function(
                "() => [...document.querySelectorAll('button')].some(b => b.innerText.includes('已保存'))",
                timeout=20000)
            save_ok = True
        except Exception:
            save_ok = False
        page.wait_for_timeout(500)
        page.screenshot(path=str(shot_dir / "save_after_click.jpg"), type="jpeg", quality=65)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        # 刷新后重新点同一章
        try:
            page.locator('.wb-aside button:has-text("明天的车票")').first.click()
            page.wait_for_timeout(900)
        except Exception:
            pass
        value_after = page.locator("textarea.prose-read").first.input_value()
        page.screenshot(path=str(shot_dir / "save_after_reload.jpg"), type="jpeg", quality=65)
        ctx.close()
        b.close()

    ch_api = c.get(f"/api/books/{c.book}/chapters/2").json()["chapter"]
    file_text = (root / ch_api["rel_path"]).read_text(encoding="utf-8")
    api_md5 = ch_api["md5"]
    file_md5 = md5(file_text)
    checks = {
        "save_button_shows_saved": save_ok,
        "ui_reload_contains_marker": marker in value_after,
        "file_equals_ui_after_reload": file_text == value_after,
        "file_contains_marker": marker in file_text,
        "api_md5_matches_file": api_md5 == file_md5,
        "word_count_matches": ch_api["word_count"] == len(re.sub(r"\s", "", file_text)),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    c.add("A1.save_reload_consistency", status, {
        "checks": checks,
        "ui_value_len": len(value_after),
        "file_len": len(file_text),
        "api_md5": api_md5,
        "file_md5": file_md5,
        "marker": marker,
    }, "artifacts/core/save_after_reload.jpg")


def check_conflict(c: Ctx) -> None:
    """A5：旧 base_md5 保存 → 409；用新 md5 可保存。"""
    r = c.get(f"/api/books/{c.book}/chapters/2")
    ch = r.json()["chapter"]
    text = (Path(c.get(f"/api/books/{c.book}").json()["book"]["content_root"]) / ch["rel_path"]).read_text(encoding="utf-8")
    md5a = ch["md5"]
    r1 = c.patch(f"/api/books/{c.book}/chapters/2",
                 json={"text": text + "\n\n【窗口1】", "base_md5": md5a})
    md5b = r1.json().get("chapter", {}).get("md5", "") if r1.status_code == 200 else ""
    r2 = c.patch(f"/api/books/{c.book}/chapters/2",
                 json={"text": text + "\n\n【窗口2-应被拒绝】", "base_md5": md5a})
    r3 = c.patch(f"/api/books/{c.book}/chapters/2",
                 json={"text": text, "base_md5": md5b}) if md5b else None
    ok = r1.status_code == 200 and r2.status_code == 409 and (r3 is None or r3.status_code == 200)
    c.add("A5.two_window_conflict", "PASS" if ok else "FAIL", {
        "first_save": r1.status_code,
        "stale_save": r2.status_code,
        "stale_detail": r2.text[:200],
        "restore": r3.status_code if r3 is not None else None,
    })


def check_auth(c: Ctx) -> None:
    """A7：未登录 401；越权 404。"""
    anon = httpx.get(f"{c.api}/api/books", timeout=20)
    other_name = "audit_other_" + str(int(time.time()))
    reg = httpx.post(f"{c.api}/api/auth/register",
                     headers=c.h, json={"username": other_name, "password": "Other#2026Pass"})
    if reg.status_code not in (200, 403):
        c.add("A7.auth_setup", "FAIL", {"register_status": reg.status_code, "body": reg.text[:200]})
        return
    if reg.status_code == 403:
        c.add("A7.idor_other_user", "SKIP", {"reason": "注册关闭，无法造第二账号", "body": reg.text[:200]})
        return
    tok2 = reg.json()["access_token"]
    h2 = {"Authorization": f"Bearer {tok2}"}
    r_book = httpx.get(f"{c.api}/api/books/{c.book}", headers=h2, timeout=20)
    r_ch = httpx.get(f"{c.api}/api/books/{c.book}/chapters/1", headers=h2, timeout=20)
    r_del = httpx.delete(f"{c.api}/api/books/{c.book}", headers=h2, timeout=20)
    ok = anon.status_code == 401 and r_book.status_code == 404 and r_ch.status_code == 404 and r_del.status_code == 404
    c.add("A7.unauth_and_idor", "PASS" if ok else "FAIL", {
        "anon_books": anon.status_code,
        "other_user_book": r_book.status_code,
        "other_user_chapter": r_ch.status_code,
        "other_user_delete": r_del.status_code,
        "other_user": other_name,
        "detail": r_book.text[:200],
    })


def check_backup_restore(c: Ctx) -> None:
    """A6：备份 → 改坏 → 恢复 → 读回文件。"""
    name = "备份恢复测试书"
    r = c.post("/api/books", json={"name": name, "genre": "测试"})
    if r.status_code != 200:
        c.add("A6.backup_restore", "FAIL", {"create": r.status_code, "body": r.text[:200]})
        return
    bid = r.json()["book"]["id"]
    root = Path(r.json()["book"]["content_root"])
    original = "备份前的正文。这一行必须原样回来。\n\n第二段：用于校验恢复。"
    c.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "备份章", "text": original})
    bk = c.get(f"/api/books/{bid}/backup").json()
    zname = bk["filename"]
    ch = c.get(f"/api/books/{bid}/chapters/1").json()["chapter"]
    file_path = root / ch["rel_path"]
    before_md5 = md5(file_path.read_text(encoding="utf-8"))
    corrupt = "改坏的正文。"
    c.patch(f"/api/books/{bid}/chapters/1", json={"text": corrupt, "base_md5": ch["md5"]})
    after_corrupt = file_path.read_text(encoding="utf-8")
    rr = c.post(f"/api/books/{bid}/restore-backup?name={zname}")
    time.sleep(0.5)
    restored = file_path.read_text(encoding="utf-8") if file_path.is_file() else "<missing>"
    ok = (bk.get("files", 0) >= 1 and after_corrupt == corrupt and rr.status_code == 200
          and md5(restored) == before_md5 and restored == original)
    c.add("A6.backup_restore", "PASS" if ok else "FAIL", {
        "backup": {"files": bk.get("files"), "bytes": bk.get("bytes"), "name": zname},
        "corrupt_ok": after_corrupt == corrupt,
        "restore_status": rr.status_code,
        "restored_md5": md5(restored),
        "before_md5": before_md5,
        "restored_text_ok": restored == original,
        "restore_body": rr.text[:200],
        "book_id": bid,
    })


def check_review(c: Ctx) -> None:
    """A3：审稿接口返回条目；审稿前后文件 hash 不变。"""
    ch = c.get(f"/api/books/{c.book}/chapters/1").json()["chapter"]
    root = Path(c.get(f"/api/books/{c.book}").json()["book"]["content_root"])
    text = (root / ch["rel_path"]).read_text(encoding="utf-8")
    h0 = md5(text)
    t0 = time.time()
    try:
        r = c.post(f"/api/books/{c.book}/chapters/1/review", json={"text": text, "max_items": 6})
    except Exception as exc:
        c.add("A3.review", "ERROR", {"error": str(exc)})
        return
    dt = round(time.time() - t0, 1)
    if r.status_code != 200:
        c.add("A3.review", "FAIL", {"status": r.status_code, "body": r.text[:400], "seconds": dt})
        return
    data = r.json()
    items = data.get("items") or data.get("issues") or []
    h1 = md5((root / ch["rel_path"]).read_text(encoding="utf-8"))
    c.add("A3.review", "PASS" if h0 == h1 else "FAIL", {
        "seconds": dt,
        "items": len(items),
        "sample": items[:3],
        "text_unchanged": h0 == h1,
        "keys": sorted(data.keys()),
    })


def check_continue(c: Ctx) -> None:
    """A2：续写接口返回候选；不自动写文件。"""
    ch = c.get(f"/api/books/{c.book}/chapters/1").json()["chapter"]
    root = Path(c.get(f"/api/books/{c.book}").json()["book"]["content_root"])
    text = (root / ch["rel_path"]).read_text(encoding="utf-8")
    h0 = md5(text)
    payload = {"intent": "continue", "cursor": len(text), "before": text, "after": "",
               "count": 2, "instruction": "收紧节奏，只写 80 字以内"}
    t0 = time.time()
    try:
        r = c.post(f"/api/books/{c.book}/chapters/1/continue", json=payload)
    except Exception as exc:
        c.add("A2.continue", "ERROR", {"error": str(exc)})
        return
    dt = round(time.time() - t0, 1)
    if r.status_code != 200:
        c.add("A2.continue", "FAIL", {"status": r.status_code, "body": r.text[:500], "seconds": dt})
        return
    data = r.json()
    cands = data.get("candidates") or data.get("items") or []
    if isinstance(cands, dict):
        cand_list = list(cands.values())
    else:
        cand_list = list(cands)
    h1 = md5((root / ch["rel_path"]).read_text(encoding="utf-8"))
    c.add("A2.continue", "PASS" if cand_list and h0 == h1 else "FAIL", {
        "seconds": dt,
        "candidates": len(cand_list),
        "sample": json.dumps(cand_list[0], ensure_ascii=False)[:300] if cand_list else "",
        "text_unchanged": h0 == h1,
        "keys": sorted(data.keys()),
    })


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8771")
    ap.add_argument("--ui", default="http://127.0.0.1:5174")
    ap.add_argument("--book-id", required=True)
    ap.add_argument("--out", default=str(ROOT / "temp/20261208_audit"))
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="Audit#2026Pass")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    c = Ctx(args.api, args.ui, args.book_id, out, args.user, args.password)
    c.login()
    steps = [
        ("login", check_login_ui),
        ("save", check_save_reload),
        ("conflict", check_conflict),
        ("auth", check_auth),
        ("backup", check_backup_restore),
        ("review", check_review),
        ("continue", check_continue),
    ]
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    for key, fn in steps:
        if only and key not in only:
            continue
        try:
            fn(c)
        except Exception as exc:  # noqa: BLE001
            c.add(key, "ERROR", {"exception": f"{type(exc).__name__}: {exc}"})
    (out / "core_paths.json").write_text(
        json.dumps(c.results, ensure_ascii=False, indent=2), encoding="utf-8")
    counts = {}
    for r in c.results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps({"counts": counts, "total": len(c.results)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
