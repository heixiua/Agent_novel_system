/**
 * dist65 打包产物验收：保存状态机 / 设定卡双弹簧下划线 / 机械数字滚轮。
 * 直连安装版起的 HTTP 服务（默认 8803），只验打包后的 CSS/JS 是否跑对。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8803";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_dist65";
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
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(900);
  rec.loginOk = !page.url().includes("/login");

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  await page.locator(".chapter-row").first().click();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/dist65_${tag}_workspace.png` });

  // #17 保存状态机：延迟 PATCH，确保能抓到「保存中」
  await page.route("**/api/books/*/chapters/*", async (route) => {
    if (route.request().method() === "PATCH") await new Promise((r) => setTimeout(r, 420));
    await route.continue();
  });
  const saveBtn = page.locator("header button.btn-primary").first();
  const readSave = () => saveBtn.evaluate((el) => ({
    text: el.textContent?.trim(), w: Math.round(el.getBoundingClientRect().width),
    phase: el.dataset.phase, disabled: el.disabled,
  }));
  const saveBefore = await readSave();
  await saveBtn.evaluate((el) => el.click());
  await page.waitForTimeout(120);
  const saveMid = await readSave();
  await page.screenshot({ path: `${OUT}/dist65_${tag}_save_saving.png` });
  await page.waitForTimeout(500);
  const saveDone = await readSave();
  await page.screenshot({ path: `${OUT}/dist65_${tag}_save_saved.png` });
  await page.waitForTimeout(1500);
  const saveIdle = await readSave();
  rec.save = { before: saveBefore, mid: saveMid, done: saveDone, idle: saveIdle };
  await page.unroute("**/api/books/*/chapters/*");

  // #32 设定卡双弹簧下划线：详情 -> 关系
  await page.locator('.sidebar-tab:has-text("设定")').click();
  await page.waitForTimeout(700);
  await page.locator('.asset-row-main', { hasText: "雾港灯塔设定" }).click();
  await page.waitForTimeout(600);
  const tabs = page.locator(".asset-editor-tabs .tab");
  const ink = page.locator(".asset-editor-tabs .asset-tab-ink");
  const soft = page.locator(".asset-editor-tabs .asset-tab-ink-soft");
  const tabInfo = async () => ({
    buttons: await tabs.evaluateAll((els) => els.map((el) => ({ text: el.textContent?.trim(), on: el.getAttribute("data-on"), x: el.offsetLeft, w: el.offsetWidth }))),
    ink: await ink.evaluate((el) => { const s = getComputedStyle(el); return { transform: s.transform, width: s.width, duration: s.transitionDuration }; }),
    soft: await soft.evaluate((el) => { const s = getComputedStyle(el); return { transform: s.transform, width: s.width, duration: s.transitionDuration }; }),
  });
  const tabsBefore = await tabInfo();
  await tabs.nth(1).evaluate((el) => el.click());
  await page.waitForTimeout(70);
  const tabsMid = await tabInfo();
  await page.screenshot({ path: `${OUT}/dist65_${tag}_tabs_mid70.png` });
  await page.waitForTimeout(420);
  const tabsAfter = await tabInfo();
  await page.screenshot({ path: `${OUT}/dist65_${tag}_tabs_relations.png` });
  rec.tabs = { before: tabsBefore, mid: tabsMid, after: tabsAfter };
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
  await page.screenshot({ path: `${OUT}/dist65_${tag}_mech_roll_60.png` });
  await page.waitForTimeout(220);
  const mechAfter = await page.evaluate(() => {
    const root = document.querySelector(".topbar-mech .mech-roll");
    return { text: root?.textContent, digits: [...(root?.querySelectorAll(".mech-roll-digit") || [])].map((el) => ({ text: el.textContent, opacity: getComputedStyle(el).opacity, transform: getComputedStyle(el).transform })) };
  });
  await ta.fill(original);
  await page.waitForTimeout(350);
  rec.mech = { beforeText, mid: mechMid, after: mechAfter, restored: await mech.innerText() };

  rec.layout = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
    topbar: Math.round(document.querySelector("header")?.getBoundingClientRect().height || 0),
  }));
  report.viewports[tag] = rec;
  await ctx.close();
}

await browser.close();
fs.writeFileSync(`${OUT}/dist65_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
