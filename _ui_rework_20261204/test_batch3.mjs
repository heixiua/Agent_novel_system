/**
 * 第三批：#01 弹性按压 / #18 浮层展开 / #19 保存成功形变。
 * 只验运动语法，不改书稿；保存仍走原文本。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";
const BASE = "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_motion3";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await ctx.newPage();
const logs = [];
page.on("console", (m) => { if (["error", "warning"].includes(m.type())) logs.push({ type: m.type(), text: m.text() }); });
await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
const ins = page.locator("input");
await ins.nth(0).fill("admin"); await ins.nth(1).fill("Review#20261204");
await page.locator('button[type="submit"]').first().click(); await page.waitForTimeout(900);
await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1500);
await page.locator(".chapter-row").first().click(); await page.waitForTimeout(1200);

const report = { press: {}, menu: {}, success: {}, console: logs };

// #01 主按钮按压：按下 90ms 内缩到 0.96，释放走 300ms 弹簧
const saveBtn = page.locator("header button.btn-primary").first();
const box = await saveBtn.boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down();
await page.waitForTimeout(120);
report.press.mid = await saveBtn.evaluate((el) => {
  const s = getComputedStyle(el);
  return { phase: el.dataset.phase, transform: s.transform, duration: s.transitionDuration, timing: s.transitionTimingFunction };
});
await page.screenshot({ path: `${OUT}/press_mid120.png` });
await page.mouse.up();
await page.waitForTimeout(60);
report.press.release = await saveBtn.evaluate((el) => {
  const s = getComputedStyle(el);
  return { phase: el.dataset.phase, transform: s.transform, duration: s.transitionDuration, timing: s.transitionTimingFunction };
});
await page.waitForTimeout(300);
report.press.settled = await saveBtn.evaluate((el) => {
  const s = getComputedStyle(el);
  return { phase: el.dataset.phase, transform: s.transform, duration: s.transitionDuration, timing: s.transitionTimingFunction };
});

// #19 保存成功：等请求返回，检查图标换成了对勾
await page.waitForTimeout(900);
report.success.saved = await saveBtn.evaluate((el) => ({
  phase: el.dataset.phase,
  text: el.textContent?.trim(),
  hasCheck: !!el.querySelector(".save-check"),
  checkAnimation: el.querySelector(".save-check") ? getComputedStyle(el.querySelector(".save-check")).animationName : null,
  checkDuration: el.querySelector(".save-check") ? getComputedStyle(el.querySelector(".save-check")).animationDuration : null,
}));
await page.screenshot({ path: `${OUT}/save_check_saved.png` });
await page.waitForTimeout(1500);
report.success.idle = await saveBtn.evaluate((el) => ({ phase: el.dataset.phase, text: el.textContent?.trim(), hasCheck: !!el.querySelector(".save-check") }));

// #18 悬浮菜单展开：模式下拉
const modeBtn = page.locator("button.mode-pill").filter({ hasText: "模式" }).first();
await modeBtn.click();
await page.waitForTimeout(45);
report.menu.mid = await page.evaluate(() => {
  const el = document.querySelector(".menu-pop");
  if (!el) return null;
  const s = getComputedStyle(el);
  return { animationName: s.animationName, animationDuration: s.animationDuration, timing: s.animationTimingFunction, transform: s.transform, opacity: s.opacity };
});
await page.screenshot({ path: `${OUT}/menu_pop_45.png` });
await page.waitForTimeout(180);
report.menu.after = await page.evaluate(() => {
  const el = document.querySelector(".menu-pop");
  if (!el) return null;
  const s = getComputedStyle(el);
  return { animationName: s.animationName, transform: s.transform, opacity: s.opacity };
});
await page.keyboard.press("Escape");
await page.waitForTimeout(250);

// #18 遮罩淡入：工具面板
await page.locator("button.mode-pill").filter({ hasText: "工具" }).first().click();
await page.waitForTimeout(45);
report.menu.scrim = await page.evaluate(() => {
  const el = document.querySelector(".scrim");
  if (!el) return null;
  const s = getComputedStyle(el);
  return { animationName: s.animationName, animationDuration: s.animationDuration, opacity: s.opacity };
});
await page.screenshot({ path: `${OUT}/tools_scrim_45.png` });
await page.keyboard.press("Escape");
await page.waitForTimeout(250);

// #18 章节右键菜单展开（由行尾操作钮触发）
await page.locator(".chapter-row").first().hover();
await page.locator('button[aria-label^="章节操作"]').first().click();
await page.waitForTimeout(45);
report.menu.ctx = await page.evaluate(() => {
  const el = document.querySelector(".ctx-menu");
  if (!el) return null;
  const s = getComputedStyle(el);
  return { animationName: s.animationName, animationDuration: s.animationDuration, transform: s.transform, opacity: s.opacity };
});
await page.screenshot({ path: `${OUT}/ctx_menu_45.png` });
await page.keyboard.press("Escape");
await page.waitForTimeout(220);
report.menu.ctxEsc = await page.locator(".ctx-menu").count();

fs.writeFileSync(`${OUT}/batch3_report.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
await ctx.close(); await browser.close();
