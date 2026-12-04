/**
 * dist67 减少动效验收：第四批三条必须被全局 reduce 覆盖，不留下慢过渡。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8805";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_dist67";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, reducedMotion: "reduce" });
const page = await ctx.newPage();
const logs = [];
page.on("console", (m) => { if (["error", "warning"].includes(m.type())) logs.push({ type: m.type(), text: m.text() }); });
await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
const ins = page.locator("input");
await ins.nth(0).fill("admin"); await ins.nth(1).fill("Review#20261204");
await page.locator('button[type="submit"]').first().click(); await page.waitForTimeout(900);
await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1500);
await page.locator(".chapter-row").first().click(); await page.waitForTimeout(1200);

const report = { base: BASE, media: await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches), console: logs };

// #65 卷列表：transition-duration 必须被压到 1e-06s
const volBody = page.locator(".volume-row + .list-reveal").first();
const volBtn = page.locator(".volume-row button[aria-expanded]").first();
report.vol = { openBefore: await volBody.evaluate((el) => ({ h: el.getBoundingClientRect().height, dur: getComputedStyle(el).transitionDuration })) };
await volBtn.click(); await page.waitForTimeout(30);
report.vol.after30 = await volBody.evaluate((el) => ({ h: Math.round(el.getBoundingClientRect().height * 10) / 10, dur: getComputedStyle(el).transitionDuration, grid: getComputedStyle(el).gridTemplateRows }));
await page.waitForTimeout(50);
report.vol.settled = await volBody.evaluate((el) => ({ h: Math.round(el.getBoundingClientRect().height * 10) / 10, dur: getComputedStyle(el).transitionDuration }));

// 打开新设定弹窗
await page.locator('.sidebar-tab[title="设定"]').click(); await page.waitForTimeout(120);
await page.locator('button[aria-label="新建设定"]').click(); await page.waitForTimeout(40);
await page.locator('.ctx-menu button').filter({ hasText: "新建设定" }).first().click(); await page.waitForTimeout(80);
const card = page.locator(".dlg.asset-card").first();

// #67 开关：按住 30ms 即应到宽，transition 1e-06s
const toggle = card.locator(".ph-pwr").first();
await toggle.scrollIntoViewIfNeeded();
const tbox = await toggle.boundingBox();
const knob = toggle.locator(".ph-pwr-knob");
report.switch = { before: await knob.evaluate((el) => ({ w: getComputedStyle(el).width, dur: getComputedStyle(el).transitionDuration })) };
await page.mouse.move(tbox.x + tbox.width - 22, tbox.y + tbox.height / 2);
await page.mouse.down(); await page.waitForTimeout(30);
report.switch.pressed = await knob.evaluate((el) => ({ w: getComputedStyle(el).width, dur: getComputedStyle(el).transitionDuration }));
await page.mouse.up(); await page.waitForTimeout(40);
report.switch.settled = await knob.evaluate((el) => ({ w: getComputedStyle(el).width, dur: getComputedStyle(el).transitionDuration }));

// #64 空名称：animation-duration 必须 1e-06s
const nameInput = card.locator("input.asset-name-input");
const saveBtn = card.locator("button").filter({ hasText: "保存更改" }).first();
await saveBtn.evaluate((el) => el.click()); await page.waitForTimeout(30);
report.error = await nameInput.evaluate((el) => {
  const s = getComputedStyle(el);
  return { invalid: el.dataset.invalid ?? null, color: s.color, animationName: s.animationName, animationDuration: s.animationDuration, boxShadow: s.boxShadow };
});
await page.screenshot({ path: `${OUT}/dist67_reduced_error.png` });
report.layout = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
fs.writeFileSync(`${OUT}/reduced_dist67.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
await ctx.close(); await browser.close();
