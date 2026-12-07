#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DB-05 侧栏拖拽实测：真实鼠标拖分隔条到 196/243/320/380，量工具行是否溢出/裁切。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def login(page, base, user, pwd):
    page.goto(base + "/login", wait_until="domcontentloaded")
    page.wait_for_timeout(500)
    if "/login" not in page.url:
        return
    page.fill("#username", user)
    page.fill("#password", pwd)
    page.click("button[type=submit]")
    page.wait_for_url("**/", timeout=15000)
    page.wait_for_timeout(1000)


def measure(page, target, shot):
    page.evaluate("() => localStorage.removeItem('moan:leftWidth')")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(1400)
    # 真实拖拽：从默认宽度（约 320）的分隔条拖到目标宽度
    split = page.locator("div.cursor-col-resize").first
    box = split.bounding_box()
    if box:
        page.mouse.move(box["x"] + 2, box["y"] + 200)
        page.mouse.down()
        page.mouse.move(target, box["y"] + 200, steps=12)
        page.mouse.up()
        page.wait_for_timeout(500)
    m = page.evaluate(
        """() => {
          const aside = document.querySelector('aside');
          const tools = document.querySelector('.sidebar-tools') ||
            [...document.querySelectorAll('button')].find(b => (b.innerText||'').includes('排序'))?.parentElement;
          if (!aside || !tools) return {error: 'missing'};
          const ar = aside.getBoundingClientRect(), tr = tools.getBoundingClientRect();
          const btns = [...tools.querySelectorAll('button')].map(b => {
            const r = b.getBoundingClientRect();
            return {t: (b.innerText||b.title||'').slice(0,8), x: r.x, right: r.right, w: r.width};
          });
          const clipped = btns.filter(b => b.right > ar.right + 1 || b.x < ar.left - 1).length;
          return {aside_w: ar.width, tools_w: tr.width, overflow: tools.scrollWidth - tools.clientWidth,
                  right_gap: ar.right - Math.max(...btns.map(b => b.right)),
                  btn_count: btns.length, clipped, labels: btns.map(b => b.t)};
        }""")
    m["target"] = target
    m["shot"] = str(shot)
    page.screenshot(path=str(shot), type="jpeg", quality=65)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5176")
    ap.add_argument("--book-id", required=True)
    ap.add_argument("--out", default=str(ROOT / "temp/20261208_audit/final_drag"))
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="Audit#2026Pass")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    art = out / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(15000)
        login(page, args.base, args.user, args.password)
        page.goto(f"{args.base}/books/{args.book_id}", wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        for width in (196, 243, 320, 380):
            rows.append(measure(page, width, art / f"drag_{width}.jpg"))
        ctx.close()
        b.close()
    (out / "drag_metrics.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        print(r)
    print("PASS" if all(r.get("overflow") == 0 and r.get("clipped") == 0 for r in rows) else "FAIL")


if __name__ == "__main__":
    main()
