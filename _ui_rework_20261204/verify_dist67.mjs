/**
 * dist67 安装版验收：第四批 #65 侧栏就地展开 / #64 弹窗错误抖动 / #67 开关滑块拉伸。
 * 直连安装版 HTTP 服务（默认 8805），并留一帧 #18 菜单回归，确认没有把上批动效打坏。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8805";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_dist67";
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
  rec.assets = await page.evaluate(() => ({
    css: [...document.styleSheets].map((s) => s.href).filter(Boolean),
    js: [...document.scripts].map((s) => s.src).filter(Boolean),
  }));

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1500);
  await page.locator(".chapter-row").first().click(); await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/dist67_${tag}_workspace.png` });

  // #65 卷章节
  const volBody = page.locator(".volume-row + .list-reveal").first();
  const volBtn = page.locator(".volume-row button[aria-expanded]").first();
  const volStable = async () => volBody.evaluate((el) => ({
    height: Math.round(el.getBoundingClientRect().height * 10) / 10,
    grid: getComputedStyle(el).gridTemplateRows, open: el.dataset.open,
    chapters: el.querySelectorAll(".chapter-row").length,
  }));
  rec.vol = { openBefore: await volStable() };
  await volBtn.click(); await page.waitForTimeout(80);
  rec.vol.closingMid = await volStable();
  await page.screenshot({ path: `${OUT}/dist67_${tag}_vol_mid.png` });
  await page.waitForTimeout(500);
  rec.vol.closed = await volStable();
  await page.screenshot({ path: `${OUT}/dist67_${tag}_vol_closed.png` });
  await volBtn.click(); await page.waitForTimeout(120);
  rec.vol.openingMid = await volStable();
  await page.waitForTimeout(500);
  rec.vol.reopened = await volStable();

  // #65 文档子分组
  await page.locator('.sidebar-tab[title="文档"]').click(); await page.waitForTimeout(450);
  const subBtn = page.locator(".asset-subgroup button").filter({ hasText: "正文" }).first();
  const subBody = subBtn.locator("xpath=../../div[contains(@class,'list-reveal')]");
  const subStable = async () => subBody.evaluate((el) => ({
    height: Math.round(el.getBoundingClientRect().height * 10) / 10,
    grid: getComputedStyle(el).gridTemplateRows, open: el.dataset.open,
    rows: el.querySelectorAll(".asset-row").length,
  }));
  rec.docs = { openBefore: await subStable() };
  await subBtn.click(); await page.waitForTimeout(80);
  rec.docs.closingMid = await subStable();
  await page.waitForTimeout(500);
  rec.docs.closed = await subStable();
  await page.screenshot({ path: `${OUT}/dist67_${tag}_docs_closed.png` });
  await subBtn.click(); await page.waitForTimeout(120);
  rec.docs.openingMid = await subStable();
  await page.waitForTimeout(500);
  rec.docs.reopened = await subStable();

  // #18 回归：模式菜单仍从锚点展开
  await page.locator("button.mode-pill").filter({ hasText: "模式" }).first().click();
  await page.waitForTimeout(45);
  rec.menu = await page.evaluate(() => {
    const el = document.querySelector(".menu-pop");
    if (!el) return null;
    const s = getComputedStyle(el);
    return { animationName: s.animationName, duration: s.animationDuration, opacity: s.opacity, transform: s.transform };
  });
  await page.keyboard.press("Escape"); await page.waitForTimeout(220);
  rec.menuEsc = await page.locator(".menu-pop").count();

  // 新设定弹窗
  await page.locator('.sidebar-tab[title="设定"]').click(); await page.waitForTimeout(350);
  await page.locator('button[aria-label="新建设定"]').click(); await page.waitForTimeout(260);
  await page.locator('.ctx-menu button').filter({ hasText: "新建设定" }).first().click(); await page.waitForTimeout(450);
  const card = page.locator(".dlg.asset-card").first();

  // #67 开关滑块拉伸
  const toggle = card.locator(".ph-pwr").first();
  await toggle.scrollIntoViewIfNeeded();
  const tbox = await toggle.boundingBox();
  const knob = toggle.locator(".ph-pwr-knob");
  const knobState = async () => knob.evaluate((el) => {
    const s = getComputedStyle(el);
    return { width: s.width, transform: s.transform, borderRadius: s.borderRadius, transition: s.transition };
  });
  rec.switch = { before: await knobState() };
  await page.mouse.move(tbox.x + tbox.width - 22, tbox.y + tbox.height / 2);
  await page.mouse.down(); await page.waitForTimeout(90);
  rec.switch.pressed = await knobState();
  await page.screenshot({ path: `${OUT}/dist67_${tag}_switch_pressed.png` });
  await page.mouse.up(); await page.waitForTimeout(80);
  rec.switch.releasing = await knobState();
  await page.waitForTimeout(260);
  rec.switch.settled = await knobState();
  rec.switch.settledAria = await toggle.getAttribute("aria-checked");

  // #64 空名称错误抖动
  const nameInput = card.locator("input.asset-name-input");
  const saveBtn = card.locator("button").filter({ hasText: "保存更改" }).first();
  await saveBtn.evaluate((el) => el.click()); await page.waitForTimeout(200);
  rec.error = await nameInput.evaluate((el) => {
    const s = getComputedStyle(el);
    return {
      invalid: el.dataset.invalid ?? null, ariaInvalid: el.getAttribute("aria-invalid"),
      animationName: s.animationName, animationDuration: s.animationDuration,
      color: s.color, boxShadow: s.boxShadow, value: el.value,
    };
  });
  rec.errorText = await card.locator("#asset-editor-err").textContent().catch(() => null);
  const ir = await nameInput.boundingBox();
  const cr = await card.boundingBox();
  rec.errorFieldVisible = !!ir && !!cr && ir.y >= cr.y && ir.y + ir.height <= cr.y + cr.height;
  await page.screenshot({ path: `${OUT}/dist67_${tag}_name_invalid.png` });
  await page.waitForTimeout(360);
  await nameInput.fill("抖动验收"); await page.waitForTimeout(120);
  rec.errorRecovered = await nameInput.evaluate((el) => ({
    invalid: el.dataset.invalid ?? null, animationName: getComputedStyle(el).animationName, value: el.value,
  }));
  rec.errorTextAfterType = await card.locator("#asset-editor-err").count();

  rec.layout = await page.evaluate(() => ({
    viewport: `${innerWidth}x${innerHeight}`,
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    topbar: Math.round(document.querySelector("header")?.getBoundingClientRect().height || 0),
  }));
  report.viewports[tag] = rec;
  await ctx.close();
}

await browser.close();
fs.writeFileSync(`${OUT}/dist67_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
