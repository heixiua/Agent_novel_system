/**
 * 第四批：#65 列表就地展开（卷章节/文档子分组）/ #64 错误抖动（设定弹窗） / #67 开关滑块拉伸。
 * 只验下层动效语法与布局，不改书稿；不点保存成功，避免写数据。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";
const BASE = "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_motion4";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = {};

async function run(width, height, suffix) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  const logs = [];
  page.on("console", (m) => { if (["error", "warning"].includes(m.type())) logs.push({ type: m.type(), text: m.text() }); });
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin"); await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click(); await page.waitForTimeout(900);
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1500);
  await page.locator(".chapter-row").first().click(); await page.waitForTimeout(1200);

  const r = { console: logs };

  // #65 卷章节：条件挂载 → grid 0fr/1fr，收起后章节行仍在 DOM
  const volBody = page.locator(".volume-row + .list-reveal").first();
  const volBtn = page.locator(".volume-row button[aria-expanded]").first();
  const volStable = async () => volBody.evaluate((el) => ({
    height: Math.round(el.getBoundingClientRect().height * 10) / 10,
    grid: getComputedStyle(el).gridTemplateRows,
    open: el.dataset.open,
    chapters: el.querySelectorAll(".chapter-row").length,
  }));
  r.vol = { openBefore: await volStable() };
  await volBtn.click();
  await page.waitForTimeout(80);
  r.vol.closingMid = await volStable();
  await page.screenshot({ path: `${OUT}/vol_closing_mid_${suffix}.png` });
  await page.waitForTimeout(500);
  r.vol.closed = await volStable();
  await page.screenshot({ path: `${OUT}/vol_closed_${suffix}.png` });
  await volBtn.click();
  await page.waitForTimeout(120);
  r.vol.openingMid = await volStable();
  await page.screenshot({ path: `${OUT}/vol_opening_mid_${suffix}.png` });
  await page.waitForTimeout(500);
  r.vol.reopened = await volStable();

  // #65 文档子分组：角色组同样走 list-reveal
  await page.locator('.sidebar-tab[title="文档"]').click();
  await page.waitForTimeout(500);
  const subBtn = page.locator(".asset-subgroup button").filter({ hasText: "正文" }).first();
  const subBody = subBtn.locator("xpath=../../div[contains(@class,'list-reveal')]");
  const subStable = async () => subBody.evaluate((el) => ({
    height: Math.round(el.getBoundingClientRect().height * 10) / 10,
    grid: getComputedStyle(el).gridTemplateRows,
    open: el.dataset.open,
    rows: el.querySelectorAll(".asset-row").length,
  }));
  r.docs = { openBefore: await subStable() };
  await subBtn.click();
  await page.waitForTimeout(80);
  r.docs.closingMid = await subStable();
  await page.waitForTimeout(500);
  r.docs.closed = await subStable();
  await page.screenshot({ path: `${OUT}/docs_sub_closed_${suffix}.png` });
  await subBtn.click();
  await page.waitForTimeout(120);
  r.docs.openingMid = await subStable();
  await page.waitForTimeout(500);
  r.docs.reopened = await subStable();
  await page.screenshot({ path: `${OUT}/docs_sub_open_${suffix}.png` });

  // 打开新设定弹窗，测 #67 / #64
  await page.locator('.sidebar-tab[title="设定"]').click();
  await page.waitForTimeout(350);
  await page.locator('button[aria-label="新建设定"]').click();
  await page.waitForTimeout(260);
  await page.locator('.ctx-menu button').filter({ hasText: "新建设定" }).first().click();
  await page.waitForTimeout(450);
  const card = page.locator(".dlg.asset-card").first();

  // #67 开关滑块拉伸：按住时 19px → 25px，松手回落并落位
  const toggle = card.locator(".ph-pwr").first();
  await toggle.scrollIntoViewIfNeeded();
  const tbox = await toggle.boundingBox();
  const knob = toggle.locator(".ph-pwr-knob");
  const knobState = async () => knob.evaluate((el) => {
    const s = getComputedStyle(el);
    return { width: s.width, transform: s.transform, borderRadius: s.borderRadius, transition: s.transition };
  });
  r.switch = { before: await knobState() };
  await page.mouse.move(tbox.x + tbox.width - 22, tbox.y + tbox.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(90);
  r.switch.pressed = await knobState();
  await page.screenshot({ path: `${OUT}/switch_stretch_pressed_${suffix}.png` });
  await page.mouse.up();
  await page.waitForTimeout(80);
  r.switch.releasing = await knobState();
  await page.waitForTimeout(260);
  r.switch.settled = await knobState();
  r.switch.settledAria = await toggle.getAttribute("aria-checked");

  // #64 空名称错误抖动：只校验，不落库
  const nameInput = card.locator("input.asset-name-input");
  const saveBtn = card.locator("button").filter({ hasText: "保存更改" }).first();
  // 走 DOM click，不让 Playwright 为了点底栏把弹窗内部滚到底；真实用户点保存后应能看到字段抖动
  await saveBtn.evaluate((el) => el.click());
  await page.waitForTimeout(200);
  const fieldState = async () => nameInput.evaluate((el) => {
    const s = getComputedStyle(el);
    return {
      invalid: el.dataset.invalid ?? null,
      ariaInvalid: el.getAttribute("aria-invalid"),
      animationName: s.animationName,
      animationDuration: s.animationDuration,
      color: s.color,
      boxShadow: s.boxShadow,
      value: el.value,
    };
  });
  r.error = { shaking: await fieldState(), errText: await card.locator("#asset-editor-err").textContent().catch(() => null) };
  const ir = await nameInput.boundingBox();
  const cr = await card.boundingBox();
  r.error.fieldVisible = !!ir && !!cr && ir.y >= cr.y && ir.y + ir.height <= cr.y + cr.height;
  r.error.fieldRect = ir;
  await page.screenshot({ path: `${OUT}/name_invalid_shake_${suffix}.png` });
  await page.waitForTimeout(360);
  r.error.settled = await fieldState();
  await nameInput.fill("抖动验收");
  await page.waitForTimeout(120);
  r.error.afterType = await fieldState();
  r.error.errAfterType = await card.locator("#asset-editor-err").count();
  await page.screenshot({ path: `${OUT}/name_invalid_recovered_${suffix}.png` });

  r.layout = await page.evaluate(() => ({
    viewport: `${innerWidth}x${innerHeight}`,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    overflowX: document.documentElement.scrollWidth > innerWidth,
  }));
  r.console = logs;
  await ctx.close();
  return r;
}

report["1366"] = await run(1366, 768, "1366x768");
report["2560"] = await run(2560, 1440, "2560x1440");
fs.writeFileSync(`${OUT}/batch4_report.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2));
await browser.close();
