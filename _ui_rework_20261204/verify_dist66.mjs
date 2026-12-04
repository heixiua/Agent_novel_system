/**
 * dist66 打包验收：第三批 #01 按压 / #18 浮层展开 / #19 保存成功形变。
 * 直连安装版 HTTP 服务（默认 8805），验生产 CSS/JS 是否跑对。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8805";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_dist66";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = { base: BASE, when: new Date().toISOString(), viewports: {} };

for (const vp of [{ w: 1366, h: 768 }, { w: 2560, h: 1440 }]) {
  const tag = `${vp.w}x${vp.h}`;
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const logs = [];
  page.on("console", (m) => { if (["error", "warning"].includes(m.type())) logs.push({ type: m.type(), text: m.text() }); });
  const rec = { console: logs };

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin"); await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click(); await page.waitForTimeout(900);
  rec.loginOk = !page.url().includes("/login");

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1500);
  await page.locator(".chapter-row").first().click(); await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/dist66_${tag}_workspace.png` });

  // #01 主按钮按压：按住 120ms 抓 0.96，松开抓弹簧回程
  const saveBtn = page.locator("header button.btn-primary").first();
  const box = await saveBtn.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(120);
  rec.press = await saveBtn.evaluate((el) => {
    const s = getComputedStyle(el);
    return { transform: s.transform, duration: s.transitionDuration, timing: s.transitionTimingFunction };
  });
  await page.screenshot({ path: `${OUT}/dist66_${tag}_press_mid120.png` });
  await page.mouse.up();
  await page.waitForTimeout(60);
  rec.release = await saveBtn.evaluate((el) => {
    const s = getComputedStyle(el);
    return { transform: s.transform, duration: s.transitionDuration, timing: s.transitionTimingFunction };
  });
  await page.waitForTimeout(800);

  // #19 保存成功：对勾 + 0.3s 弹入
  rec.success = await saveBtn.evaluate((el) => {
    const c = el.querySelector(".save-check");
    const s = c ? getComputedStyle(c) : null;
    return { phase: el.dataset.phase, text: el.textContent?.trim(), hasCheck: !!c, animation: s?.animationName, duration: s?.animationDuration };
  });
  await page.screenshot({ path: `${OUT}/dist66_${tag}_save_check.png` });
  await page.waitForTimeout(1500);

  // #18 模式菜单展开 + Esc 关闭（上一轮测试暴露的自锁）
  await page.locator("button.mode-pill").filter({ hasText: "模式" }).first().click();
  await page.waitForTimeout(45);
  rec.menu = await page.evaluate(() => {
    const el = document.querySelector(".menu-pop");
    if (!el) return null;
    const s = getComputedStyle(el);
    return { animationName: s.animationName, duration: s.animationDuration, timing: s.animationTimingFunction, opacity: s.opacity, transform: s.transform };
  });
  await page.screenshot({ path: `${OUT}/dist66_${tag}_menu_45.png` });
  await page.waitForTimeout(180);
  await page.screenshot({ path: `${OUT}/dist66_${tag}_menu_open.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(220);
  rec.menuEsc = await page.locator(".menu-pop").count();

  // #18 遮罩淡入：工具面板
  await page.locator("button.mode-pill").filter({ hasText: "工具" }).first().click();
  await page.waitForTimeout(45);
  rec.scrim = await page.evaluate(() => {
    const el = document.querySelector(".scrim");
    if (!el) return null;
    const s = getComputedStyle(el);
    return { animationName: s.animationName, duration: s.animationDuration, opacity: s.opacity };
  });
  await page.screenshot({ path: `${OUT}/dist66_${tag}_tools_45.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(220);
  rec.toolsEsc = await page.locator('[role="dialog"]').count();

  // #18 章节操作菜单展开
  await page.locator(".chapter-row").first().hover();
  await page.locator('button[aria-label^="章节操作"]').first().click();
  await page.waitForTimeout(45);
  rec.ctx = await page.evaluate(() => {
    const el = document.querySelector(".ctx-menu");
    if (!el) return null;
    const s = getComputedStyle(el);
    return { animationName: s.animationName, duration: s.animationDuration, opacity: s.opacity, transform: s.transform };
  });
  await page.screenshot({ path: `${OUT}/dist66_${tag}_ctx_menu_45.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(220);
  rec.ctxEsc = await page.locator(".ctx-menu").count();

  rec.layout = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
    topbar: Math.round(document.querySelector("header")?.getBoundingClientRect().height || 0),
  }));
  report.viewports[tag] = rec;
  await ctx.close();
}

await browser.close();
fs.writeFileSync(`${OUT}/dist66_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
