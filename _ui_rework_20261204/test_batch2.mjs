/**
 * 第二批：保存状态机 / 设定卡双弹簧下划线 / 机械数字滚轮。
 * 只验交互与动效，不改书稿：保存用原文本，字数测试后恢复。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_motion";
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

const report = { save: {}, tabs: {}, mech: {}, console: logs };

// #17 保存状态机：延迟 PUT，确保能抓到「保存中」
await page.route("**/api/books/*/chapters/*", async (route) => {
  if (route.request().method() === "PATCH") {
    await new Promise((r) => setTimeout(r, 420));
  }
  await route.continue();
});
const saveBtn = page.locator('header button.btn-primary').first();
const saveBefore = await saveBtn.evaluate((el) => ({ text: el.textContent?.trim(), w: Math.round(el.getBoundingClientRect().width), phase: el.dataset.phase }));
await saveBtn.evaluate((el) => el.click());
await page.waitForTimeout(120);
const saveMid = await saveBtn.evaluate((el) => ({ text: el.textContent?.trim(), w: Math.round(el.getBoundingClientRect().width), phase: el.dataset.phase, disabled: el.disabled }));
await page.screenshot({ path: `${OUT}/save_saving.png` });
await page.waitForTimeout(500);
const saveDone = await saveBtn.evaluate((el) => ({ text: el.textContent?.trim(), w: Math.round(el.getBoundingClientRect().width), phase: el.dataset.phase, disabled: el.disabled }));
await page.screenshot({ path: `${OUT}/save_saved.png` });
await page.waitForTimeout(1500);
const saveIdle = await saveBtn.evaluate((el) => ({ text: el.textContent?.trim(), w: Math.round(el.getBoundingClientRect().width), phase: el.dataset.phase }));
report.save = { before: saveBefore, mid: saveMid, done: saveDone, idle: saveIdle };
await page.unroute("**/api/books/*/chapters/*");

// #32 双弹簧下划线：打开设定卡，详情 -> 关系
await page.locator('.sidebar-tab:has-text("设定")').click();
await page.waitForTimeout(700);
await page.locator('.asset-row-main', { hasText: "雾港灯塔设定" }).click();
await page.waitForTimeout(600);
const tabs = page.locator(".asset-editor-tabs .tab");
const ink = page.locator(".asset-editor-tabs .asset-tab-ink");
const soft = page.locator(".asset-editor-tabs .asset-tab-ink-soft");
const tabInfo = async () => {
  const buttons = await tabs.evaluateAll((els) =>
    els.map((el) => ({ text: el.textContent?.trim(), on: el.getAttribute("data-on"), x: el.offsetLeft, w: el.offsetWidth })),
  );
  const i = await ink.evaluate((el) => { const s = getComputedStyle(el); return { transform: s.transform, width: s.width, duration: s.transitionDuration }; });
  const a = await soft.evaluate((el) => { const s = getComputedStyle(el); return { transform: s.transform, width: s.width, duration: s.transitionDuration }; });
  return { buttons, ink: i, soft: a };
};
const tabsBefore = await tabInfo();
await tabs.nth(1).evaluate((el) => el.click());
await page.waitForTimeout(70);
const tabsMid = await tabInfo();
await page.screenshot({ path: `${OUT}/tabs_mid70.png` });
await page.waitForTimeout(420);
const tabsAfter = await tabInfo();
await page.screenshot({ path: `${OUT}/tabs_relations.png` });
report.tabs = { before: tabsBefore, mid: tabsMid, after: tabsAfter };
await page.locator('.asset-card .tool-btn[title*="关闭"]').first().click();
await page.waitForTimeout(300);

// #12 机械数字：改正文触发本章字数滚动，再恢复
const ta = page.locator("textarea").first();
const original = await ta.inputValue();
const mech = page.locator('.topbar-mech .mech-roll');
const beforeText = await mech.innerText();
await ta.fill(original + "，灯");
await page.waitForTimeout(60);
const mechMid = await page.evaluate(() => {
  const root = document.querySelector(".topbar-mech .mech-roll");
  return {
    text: root?.textContent,
    digits: [...(root?.querySelectorAll(".mech-roll-digit") || [])].map((el) => {
      const s = getComputedStyle(el);
      return { text: el.textContent, delay: s.animationDelay, duration: s.animationDuration, name: s.animationName, transform: s.transform, opacity: s.opacity };
    }),
  };
});
await page.screenshot({ path: `${OUT}/mech_roll_60.png` });
await page.waitForTimeout(220);
const mechAfter = await page.evaluate(() => {
  const root = document.querySelector(".topbar-mech .mech-roll");
  return { text: root?.textContent, digits: [...(root?.querySelectorAll(".mech-roll-digit") || [])].map((el) => ({ text: el.textContent, opacity: getComputedStyle(el).opacity, transform: getComputedStyle(el).transform })) };
});
await ta.fill(original);
await page.waitForTimeout(350);
report.mech = { beforeText, mid: mechMid, after: mechAfter, restored: await mech.innerText() };
report.console = logs;

fs.writeFileSync(`${OUT}/batch2_report.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
await ctx.close(); await browser.close();
