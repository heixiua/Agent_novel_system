"""诊断：发消息后页面 DOM 里回复到底长什么样。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from playwright.sync_api import sync_playwright

import web_ai_client as W

site = W.get_site("doubao")
with sync_playwright() as pw:
    ctx = W._launch(pw, "doubao", headless=True)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(site["url"], wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)

        box = page.locator(site["input"][0]).first
        print("input count:", page.locator(site["input"][0]).count())
        box.click()
        box.fill("请只回复四个字：通道已通")
        page.wait_for_timeout(500)

        # 发送
        sent = False
        for sel in site["send"]:
            n = page.locator(sel).count()
            print(f"send {sel!r} count={n}")
            if n > 0:
                page.locator(sel).last.click()
                sent = True
                print("clicked:", sel)
                break
        if not sent:
            page.keyboard.press("Enter")
            print("fallback Enter")

        # 轮询观察 25 秒
        for i in range(5):
            page.wait_for_timeout(5000)
            body_len = len(page.locator("body").inner_text())
            print(f"\n--- t={(i+1)*5}s body_len={body_len}")
            for sel in ["[class*='message']", "[class*='markdown']", "[data-testid]",
                        "[class*='chat']", "[class*='answer']", "[class*='reply']"]:
                try:
                    print(f"   {sel!r} count={page.locator(sel).count()}")
                except Exception as e:
                    print(f"   {sel!r} ERR {str(e)[:40]}")
            if i == 4:
                print("\n   body tail:", repr(page.locator("body").inner_text()[-500:]))
    finally:
        ctx.close()
