"""用 Playwright 无头浏览器验证 MoAn UI（不受 WebView2 GPU 合成限制，也不碰用户桌面）。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")
from playwright.sync_api import sync_playwright

BASE = os.environ.get("MOAN_BASE", "http://127.0.0.1:8791")
OUT = ROOT / "_e2e_tmp"

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    pg = b.new_page(viewport={"width": 1280, "height": 800}, locale="zh-CN")
    pg.goto(BASE, wait_until="networkidle", timeout=40000)
    pg.wait_for_timeout(2500)
    print("标题:", pg.title())

    # 登录（用户名可能已预填，只需填密码）
    try:
        pw = pg.locator("input[type=password]")
        if pw.count():
            un = pg.locator("input").first
            if not un.input_value():
                un.fill("admin")
            pw.fill("admin")
            pg.click("button:has-text('登录')")
            pg.wait_for_timeout(3500)
            print("已登录")
    except Exception as e:
        print("登录步骤:", str(e)[:120])

    pg.screenshot(path=str(OUT / "ui_books.png"), full_page=False)
    print("书架截图:", OUT / "ui_books.png")

    # 进第一本书（点书名文本）
    try:
        pg.wait_for_timeout(1500)
        cands = pg.locator("text=我在南梁写死法").first
        if cands.count():
            cands.click()
        else:
            pg.locator("a, button, [role=button]").filter(has_text="冒姓").first.click()
        pg.wait_for_timeout(5500)
        print("已进工作台 URL:", pg.url)
        pg.screenshot(path=str(OUT / "ui_workspace.png"), full_page=False)
        print("工作台截图:", OUT / "ui_workspace.png")

        # 打开 AI 会话面板（顶栏有 data-on 的按钮），验证正文区不被挤扁
        opened = False
        for sel in ("button[data-on]", "[data-chat-toggle]", "button[title*='AI']"):
            loc = pg.locator(sel)
            if loc.count():
                loc.first.click()
                pg.wait_for_timeout(2500)
                opened = True
                break
        if not opened:
            # 兜底：按 aria-label / 文本
            for txt in ("AI", "智能体", "助手"):
                loc = pg.locator(f"button[title*='{txt}'], button[aria-label*='{txt}']")
                if loc.count():
                    loc.first.click()
                    pg.wait_for_timeout(2500)
                    opened = True
                    break
        print("AI 面板已开:", opened)
        pg.screenshot(path=str(OUT / "ui_with_chat.png"), full_page=False)
        print("带AI面板截图:", OUT / "ui_with_chat.png")

        # 量一下正文区宽度（验证不被挤扁）
        try:
            w = pg.evaluate("() => { const m = document.querySelector('main'); return m ? m.getBoundingClientRect().width : 0 }")
            print(f"正文区 main 宽度: {w}px")
            h1 = pg.evaluate("() => { const h = document.querySelector('main h1'); return h ? {w: h.getBoundingClientRect().width, h: h.getBoundingClientRect().height, txt: h.textContent.trim().slice(0,20)} : null }")
            print("标题盒子:", h1)
        except Exception as e:
            print("量宽失败:", str(e)[:80])
    except Exception as e:
        print("进书/开面板:", str(e)[:150])

    b.close()
print("DONE")
