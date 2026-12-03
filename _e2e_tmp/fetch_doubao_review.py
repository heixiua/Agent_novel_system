"""抓豆包分享页渲染后的内容。用 backend venv 的 playwright。"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
from playwright.sync_api import sync_playwright

URL = "https://www.doubao.com/thread/xMVWOn606YlncLLS6"
OUT = Path(__file__).parent.parent / "docs/research/_doubao_review_raw.txt"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(locale="zh-CN", viewport={"width": 1400, "height": 1000})
    try:
        page.goto(URL, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(6000)
        # 尝试滚动加载全部
        for _ in range(8):
            page.mouse.wheel(0, 1600)
            page.wait_for_timeout(800)
        text = page.locator("body").inner_text()
        OUT.write_text(text, encoding="utf-8")
        print(f"标题: {page.title()}")
        print(f"正文长度: {len(text)}")
        print(f"保存: {OUT}")
        print("=" * 60)
        print(text[:12000])
    finally:
        browser.close()
