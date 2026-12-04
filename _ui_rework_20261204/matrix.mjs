/**
 * 第三轮补缺：全站逐控件状态矩阵（书架 / 任务 / 设置 / 工作台左栏·章头·底栏）。
 *
 * 用法：node matrix.mjs [label]
 * 输出：_ui_rework_20261204/artifacts3/<label>_<WxH>_<name>.png + <label>_metrics.json
 *
 * 口径：
 * - hover 用真实鼠标悬停，等 220ms 过渡结束再读 computed style；
 * - focus 先按一次 Tab 建立键盘模态，再 el.focus()，记录 :focus-visible 是否命中；
 * - disabled 只对实际 disabled 的元素记录，不伪造；
 * - 每类至少一张 1366 / 2560 全屏实拍，1920 同步采。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const label = process.argv[2] || "matrix";
fs.mkdirSync(OUT, { recursive: true });

const VPS = [
  { w: 1366, h: 768 },
  { w: 1920, h: 1080 },
  { w: 2560, h: 1440 },
];
const PROPS = ["color", "backgroundColor", "borderColor", "borderWidth", "boxShadow", "outline", "outlineOffset", "opacity", "cursor", "transform", "textDecorationLine"];

const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = { label, when: new Date().toISOString(), base: BASE, viewports: {} };

async function login(page) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin");
  await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1400);
  return !page.url().includes("/login");
}

function shot(page, name) {
  return page.screenshot({ path: `${OUT}/${label}_${page.__vp}_${name}.png` });
}

async function styleOf(loc) {
  return loc.evaluate((el, props) => {
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const out = { tag: el.tagName.toLowerCase(), text: (el.textContent || "").trim().slice(0, 20), w: Math.round(r.width), h: Math.round(r.height) };
    for (const p of props) out[p] = s[p];
    out.focusVisible = el.matches(":focus-visible");
    out.disabled = "disabled" in el ? !!el.disabled : false;
    return out;
  }, PROPS);
}

async function hoverState(page, selector, idx = 0) {
  const loc = page.locator(selector).nth(idx);
  if (!(await loc.count())) return null;
  await loc.scrollIntoViewIfNeeded();
  await page.mouse.move(2, 2);
  await page.waitForTimeout(120);
  const base = await styleOf(loc);
  await loc.hover();
  await page.waitForTimeout(240);
  const hover = await styleOf(loc);
  return { selector, index: idx, base, hover, changed: base.backgroundColor !== hover.backgroundColor || base.color !== hover.color || base.borderColor !== hover.borderColor || base.boxShadow !== hover.boxShadow || base.transform !== hover.transform };
}

async function focusState(page, selector, idx = 0) {
  const loc = page.locator(selector).nth(idx);
  if (!(await loc.count())) return null;
  await page.keyboard.press("Tab"); //  keyboard modality
  await loc.evaluate((el) => el.focus());
  await page.waitForTimeout(200);
  const st = await styleOf(loc);
  return { selector, index: idx, ...st };
}

async function disabledState(page, selector, idx = 0) {
  const loc = page.locator(selector).nth(idx);
  if (!(await loc.count())) return null;
  const st = await styleOf(loc);
  return st.disabled ? { selector, index: idx, ...st } : null;
}

for (const vp of VPS) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.__vp = `${vp.w}x${vp.h}`;
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { vp, consoleErrors: errors, books: {}, tasks: {}, settings: {}, workspace: {} };

  if (!(await login(page))) { rec.loginOk = false; report.viewports[vp.w] = rec; await ctx.close(); continue; }
  rec.loginOk = true;

  // ---------------- 书架 ----------------
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForTimeout(900);
  rec.books.card = await hoverState(page, ".book-card", 0);
  await shot(page, "books_card_hover");
  rec.books.newTile = await hoverState(page, ".book-tile-new", 0);
  rec.books.cardFocus = await focusState(page, ".book-card", 0);
  rec.books.newTileFocus = await focusState(page, ".book-tile-new", 0);
  rec.books.importBtn = await hoverState(page, ".masthead button.btn-ghost", 0);
  rec.books.newBtn = await hoverState(page, ".books-bar .btn-primary", 0);
  rec.books.logoutBtn = await hoverState(page, ".masthead .btn-quiet", 0);
  rec.books.newBtnFocus = await focusState(page, ".books-bar .btn-primary", 0);
  await shot(page, "books_btn_focus");

  // 新建弹层
  await page.locator(".books-bar .btn-primary").click();
  await page.waitForTimeout(400);
  rec.books.dialogInput = await hoverState(page, "#bname", 0);
  rec.books.dialogInputFocus = await focusState(page, "#bname", 0);
  rec.books.dialogCreate = await hoverState(page, ".dlg .btn-primary", 0);
  rec.books.dialogCancel = await hoverState(page, ".dlg .btn-quiet", 0);
  await shot(page, "books_dialog_focus");
  await page.locator('.dlg .tool-btn[aria-label="关闭"]').click();
  await page.waitForTimeout(300);
  rec.books.dialogClosed = (await page.locator('.dlg[role="dialog"]').count()) === 0;

  // ---------------- 任务页 ----------------
  await page.goto(`${BASE}/tasks`, { waitUntil: "networkidle" });
  await page.waitForTimeout(900);
  rec.tasks.rowCount = await page.locator(".task-item").count();
  if (rec.tasks.rowCount) {
    rec.tasks.row = await hoverState(page, ".task-item", 0);
    rec.tasks.rowFocus = await focusState(page, ".task-item", 0);
    await page.locator(".task-item").first().click();
    await page.waitForTimeout(500);
    rec.tasks.rowSelected = await styleOf(page.locator(".task-item").first());
  }
  rec.tasks.refresh = await hoverState(page, ".books-bar .btn-ghost", 0);
  rec.tasks.refreshFocus = await focusState(page, ".books-bar .btn-ghost", 0);
  rec.tasks.back = await hoverState(page, 'a.btn-ghost[href="/"]', 0);
  await shot(page, "tasks_row_hover");
  await page.locator(".books-bar .btn-ghost").hover();
  await page.waitForTimeout(150);
  await shot(page, "tasks_refresh_hover");

  // ---------------- 工作台 ----------------
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1700);
  const ch = page.locator(".chapter-row").first();
  if (await ch.count()) { await ch.click(); await page.waitForTimeout(1500); }
  rec.workspace.chapterRow = await hoverState(page, ".chapter-row", 0);
  rec.workspace.chapterRowFocus = await focusState(page, ".chapter-row button", 0);
  await shot(page, "ws_chapter_hover");

  rec.workspace.abtn = await hoverState(page, ".abtn", 0);
  rec.workspace.abtnFocus = await focusState(page, ".abtn", 0);
  rec.workspace.abtnDisabled = await disabledState(page, ".abtn", 3);
  await shot(page, "ws_abtn_focus");

  rec.workspace.topbarBtn = await hoverState(page, ".topbar-btn", 0);
  rec.workspace.topbarFocus = await focusState(page, ".topbar-btn", 0);

  const bb = page.locator(".bbtn");
  const bbCount = await bb.count();
  rec.workspace.bbtnCount = bbCount;
  if (bbCount) {
    rec.workspace.bbtn = await hoverState(page, ".bbtn", 0);
    rec.workspace.bbtnFocus = await focusState(page, ".bbtn", 0);
    for (let i = 0; i < bbCount; i++) {
      const d = await disabledState(page, ".bbtn", i);
      if (d) { rec.workspace.bbtnDisabled = d; break; }
    }
  }
  await shot(page, "ws_footer_disabled");

  // ---------------- 设置面板 ----------------
  await page.locator('.topbar-btn[title="设置"]').click();
  await page.waitForTimeout(1800);
  rec.settings.open = (await page.locator(".dlg").count()) > 0;
  rec.settings.select = await hoverState(page, ".dlg select", 0);
  rec.settings.selectFocus = await focusState(page, ".dlg select", 0);
  rec.settings.tempInput = await hoverState(page, ".dlg input.field-xs", 0);
  rec.settings.tempFocus = await focusState(page, ".dlg input.field-xs", 0);
  rec.settings.save = await hoverState(page, ".dlg-foot .btn-primary", 0);
  rec.settings.cancel = await hoverState(page, ".dlg-foot .btn-quiet", 0);
  await shot(page, "settings_focus");

  // 保存 disabled：拦 PATCH 2.5s，让 saving=true 可测
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "PATCH") await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.locator(".dlg-foot .btn-primary").click();
  await page.waitForTimeout(350);
  rec.settings.saveDisabled = await disabledState(page, ".dlg-foot .btn-primary", 0);
  await shot(page, "settings_saving_disabled");
  await page.waitForTimeout(2600);
  await page.unroute("**/api/settings");
  await page.locator('.dlg .tool-btn[title="关闭"]').click();
  await page.waitForTimeout(300);

  rec.overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    ok: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  }));
  report.viewports[vp.w] = rec;
  await ctx.close();
}

// 汇总：每类控件在 1366/2560 的状态差异是否为空
const summary = {};
for (const [w, rec] of Object.entries(report.viewports)) {
  summary[w] = {
    books: Object.fromEntries(Object.entries(rec.books).filter(([, v]) => v && v.selector).map(([k, v]) => [k, { hoverChanged: v.changed ?? null, focusVisible: v.focusVisible ?? null }])),
    tasks: Object.fromEntries(Object.entries(rec.tasks).filter(([, v]) => v && v.selector).map(([k, v]) => [k, { hoverChanged: v.changed ?? null, focusVisible: v.focusVisible ?? null }])),
    workspace: Object.fromEntries(Object.entries(rec.workspace).filter(([, v]) => v && v.selector).map(([k, v]) => [k, { hoverChanged: v.changed ?? null, focusVisible: v.focusVisible ?? null }])),
    settings: Object.fromEntries(Object.entries(rec.settings).filter(([, v]) => v && v.selector).map(([k, v]) => [k, { hoverChanged: v.changed ?? null, focusVisible: v.focusVisible ?? null }])),
  };
}
report.summary = summary;

fs.writeFileSync(`${OUT}/${label}_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(`OK -> ${OUT}/${label}_metrics.json`);
console.log(JSON.stringify(summary, null, 2).slice(0, 4000));
await browser.close();


