#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DB-05 布局/侧栏专项审计。

视口 1024×768 / 1280×800 / 1440×900 / 1920×1080 × 左栏宽度 196/243/320/380。

断言：
  1. .sidebar-tools scrollWidth == clientWidth（工具行自身不横向溢出）
  2. 工具行每个按钮 right <= aside.right - 12（不被侧栏裁切）
  3. 页面 documentElement.scrollWidth == clientWidth（无横向滚动）
  4. 相邻按钮不重叠（后一个 left >= 前一个 right - 1）
  5. 320/380 下 6 个按钮横向分布，右侧剩余 <= 24px（不留大片空白）
  6. 196/243 下允许图标-only，但按钮不被切半、图标不重叠

输出：<out>/layout_metrics.json + <out>/artifacts/layout/<vw>_<width>.jpg
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BOOK_ID = ""

MEASURE_JS = r"""
() => {
  const aside = document.querySelector('aside.wb-aside');
  let tools = document.querySelector('.sidebar-tools');
  let rowMode = 'sidebar-tools';
  if (!tools) {
    const sortBtn = [...document.querySelectorAll('button')]
      .find(b => (b.getAttribute('title') || '').startsWith('排序'));
    tools = sortBtn ? sortBtn.parentElement : null;
    rowMode = 'legacy-row';
  }
  if (!aside || !tools) return {error: 'aside 或工具行不存在'};
  const ar = aside.getBoundingClientRect();
  const tr = tools.getBoundingClientRect();
  const btns = [...tools.querySelectorAll('button')].map((b) => {
    const r = b.getBoundingClientRect();
    const label = [...b.querySelectorAll('span')].map(s => ({
      text: (s.innerText || '').trim(),
      display: getComputedStyle(s).display,
      width: Math.round(s.getBoundingClientRect().width),
    })).filter(x => x.text);
    const svg = b.querySelector('svg');
    const sr = svg ? svg.getBoundingClientRect() : null;
    return {
      text: (b.innerText || '').trim(),
      title: b.getAttribute('title') || '',
      disabled: !!b.disabled,
      x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom,
      svg: sr ? {x: sr.x, y: sr.y, w: sr.width, h: sr.height} : null,
      labels: label,
      opacity: getComputedStyle(b).opacity,
    };
  });
  const overlaps = [];
  for (let i = 1; i < btns.length; i++) {
    if (btns[i].x < btns[i - 1].right - 1) {
      overlaps.push([btns[i - 1].text, btns[i].text, btns[i].x - btns[i - 1].right]);
    }
  }
  const clipped = btns.filter(b => b.right > ar.right + 0.5 || b.x < ar.x - 0.5)
                      .map(b => ({text: b.text, x: b.x, right: b.right, asideRight: ar.right}));
  const last = btns[btns.length - 1];
  return {
    viewport: {w: innerWidth, h: innerHeight},
    aside: {x: ar.x, right: ar.right, w: ar.width},
    tools: {x: tr.x, right: tr.right, w: tr.width, mode: rowMode,
            clientWidth: tools.clientWidth, scrollWidth: tools.scrollWidth},
    body: {scrollWidth: document.documentElement.scrollWidth,
           clientWidth: document.documentElement.clientWidth,
           scrollHeight: document.documentElement.scrollHeight},
    buttons: btns,
    count: btns.length,
    overlaps,
    clipped,
    maxRight: Math.max(...btns.map(b => b.right)),
    overflowRight: Math.max(...btns.map(b => b.right)) - ar.right,
    leftoverRight: tr.right - last.right,
    toolsOverflow: tools.scrollWidth - tools.clientWidth,
    requestedLeftWidth: Number(localStorage.getItem('moan:leftWidth') || 0),
  };
}
"""


def ensure_login(page, base: str, user: str, password: str) -> None:
    """storage_state 只对 5174 源有效；换端口时在同一浏览器里再登一次。"""
    page.goto(base.rstrip("/") + "/", wait_until="domcontentloaded")
    page.wait_for_timeout(600)
    if "/login" not in page.url:
        return
    page.fill("#username", user)
    page.fill("#password", password)
    page.click("button[type=submit]")
    page.wait_for_timeout(1500)


def measure(page, viewport, width, book, out: Path, base: str) -> dict:
    page.set_viewport_size(viewport)
    page.goto(f"{base.rstrip('/')}/books/{book}", wait_until="domcontentloaded")
    page.wait_for_timeout(500)
    page.evaluate("(w) => localStorage.setItem('moan:leftWidth', String(w))", width)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    m = page.evaluate(MEASURE_JS)
    m["requestedWidth"] = width
    tag = f'{viewport["width"]}x{viewport["height"]}_{width}'
    shot = out / "artifacts" / "layout" / f"{tag}.jpg"
    shot.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shot), type="jpeg", quality=65)
    m["screenshot"] = str(shot.relative_to(out)).replace("\\", "/")
    m["tag"] = tag
    return m


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5174")
    ap.add_argument("--state", default=str(ROOT / "temp/20261208_audit/state.json"))
    ap.add_argument("--book-id", required=True)
    ap.add_argument("--out", default=str(ROOT / "temp/20261208_audit"))
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="Audit#2026Pass")
    args = ap.parse_args()
    out = Path(args.out).resolve()

    viewports = [
        {"width": 1024, "height": 768},
        {"width": 1280, "height": 800},
        {"width": 1440, "height": 900},
        {"width": 1920, "height": 1080},
    ]
    widths = [196, 243, 320, 380]
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for vp in viewports:
            ctx = browser.new_context(viewport=vp, locale="zh-CN",
                                      storage_state=args.state)
            page = ctx.new_page()
            page.set_default_timeout(10000)
            ensure_login(page, args.base, args.user, args.password)
            for width in widths:
                m = measure(page, vp, width, args.book_id, out, args.base)
                rows.append(m)
                if "error" in m:
                    print(f'{m["tag"]}: ERROR {m["error"]}')
                else:
                    print(f'{m["tag"]}: toolsOverflow={m["toolsOverflow"]} '
                          f'overflowRight={m["overflowRight"]:.1f} leftover={m["leftoverRight"]:.1f} '
                          f'body={m["body"]["scrollWidth"]}/{m["body"]["clientWidth"]} '
                          f'overlaps={len(m["overlaps"])} clipped={len(m["clipped"])}')
            ctx.close()
        browser.close()

    # 判定
    for m in rows:
        if "error" in m:
            m["verdict"] = "ERROR"
            m["issues"] = [m["error"]]
            continue
        issues = []
        if m["toolsOverflow"] != 0:
            issues.append(f'工具行横向溢出 {m["toolsOverflow"]}px')
        if m["overflowRight"] > -12 + 0.5:
            issues.append(f'按钮右缘超出 aside-12：{m["overflowRight"]:.1f}px')
        if m["body"]["scrollWidth"] != m["body"]["clientWidth"]:
            issues.append(f'页面横向滚动：{m["body"]["scrollWidth"]} != {m["body"]["clientWidth"]}')
        if m["overlaps"]:
            issues.append(f'按钮重叠 {m["overlaps"]}')
        if m["clipped"]:
            issues.append(f'按钮被裁切 {m["clipped"]}')
        if m["requestedWidth"] in (320, 380) and m["leftoverRight"] > 24:
            issues.append(f'320/380 右侧空白过大：{m["leftoverRight"]:.1f}px')
        if m["count"] != 6:
            issues.append(f'工具行按钮数 {m["count"]} != 6')
        m["issues"] = issues
        m["verdict"] = "PASS" if not issues else "FAIL"

    (out / "layout_metrics.json").write_text(
        json.dumps({"finished": datetime.now().isoformat(timespec="seconds"), "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [r for r in rows if r["verdict"] != "PASS"]
    print(f"\n{len(rows)} 组，PASS {len(rows) - len(bad)}，FAIL {len(bad)}")
    for r in bad:
        print(f'  {r["tag"]}: {r["issues"]}')


if __name__ == "__main__":
    main()
