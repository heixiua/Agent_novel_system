/**
 * 第三轮补缺（扩展）：工作区左栏 / 章头 / 底栏 / 书架全部可见控件 / 任务 / 设置逐控件。
 * 输出：_ui_rework_20261204/artifacts3/r3b_<WxH>_<region>.png + r3b_metrics.json
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });
const VPS = [{ w: 1366, h: 768 }, { w: 1920, h: 1080 }, { w: 2560, h: 1440 }];
const PROPS = ["color", "backgroundColor", "borderColor", "borderWidth", "boxShadow", "outline", "outlineOffset", "opacity", "cursor", "transform", "textDecorationLine", "paddingLeft"];

const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = { label: "r3b", when: new Date().toISOString(), base: BASE, viewports: {} };

async function login(page) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin");
  await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1300);
  return !page.url().includes("/login");
}
function shot(page, name) { return page.screenshot({ path: `${OUT}/r3b_${page.__vp}_${name}.png` }); }
async function styleOf(loc) {
  return loc.evaluate((el, props) => {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const o = { tag: el.tagName.toLowerCase(), text: (el.textContent || "").trim().slice(0, 24), title: el.getAttribute("title"), aria: el.getAttribute("aria-label"), w: Math.round(r.width), h: Math.round(r.height) };
    for (const p of props) o[p] = s[p];
    o.focusVisible = el.matches(":focus-visible");
    o.disabled = "disabled" in el ? !!el.disabled : false;
    return o;
  }, PROPS);
}
async function probe(page, label, selector, index = 0) {
  const loc = page.locator(selector).nth(index);
  if (!(await loc.count())) return null;
  await page.mouse.move(1, 1); await page.waitForTimeout(120);
  const base = await styleOf(loc);
  await loc.hover({ force: true }); await page.waitForTimeout(250);
  const hover = await styleOf(loc);
  await page.mouse.move(1, 1); await page.waitForTimeout(120);
  await page.keyboard.press("Tab");
  await loc.evaluate((el) => el.focus()); await page.waitForTimeout(200);
  const focus = await styleOf(loc);
  return { label, selector, index, base, hover, focus,
    hoverChanged: base.backgroundColor !== hover.backgroundColor || base.color !== hover.color || base.borderColor !== hover.borderColor || base.boxShadow !== hover.boxShadow || base.opacity !== hover.opacity || base.transform !== hover.transform,
    focusVisible: focus.focusVisible, disabled: base.disabled };
}
async function probeAll(page, key, selector, nameOf = (st, i) => `${i}`) {
  const n = await page.locator(selector).count(); const out = [];
  for (let i = 0; i < n; i++) {
    const meta = await page.locator(selector).nth(i).evaluate((el) => ({ text: (el.textContent || "").trim().slice(0, 20), title: el.getAttribute("title"), aria: el.getAttribute("aria-label") }));
    const p = await probe(page, nameOf(meta, i), selector, i);
    if (p) out.push(p);
  }
  return out;
}

for (const vp of VPS) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage(); page.__vp = `${vp.w}x${vp.h}`;
  const errors = []; page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { vp, consoleErrors: errors, books: {}, tasks: {}, workspace: { sidebar: [], header: [], chapterBar: [], footer: [] }, settings: {} };
  if (!(await login(page))) { rec.loginOk = false; report.viewports[vp.w] = rec; await ctx.close(); continue; }
  rec.loginOk = true;

  // 书架
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" }); await page.waitForTimeout(800);
  rec.books.recycle = await probe(page, "回收站", 'button.btn-ghost:has-text("回收站")');
  rec.books.runs = await probe(page, "运行记录", 'a.btn-ghost:has-text("运行记录")');
  rec.books.logout = await probe(page, "退出", '.masthead .btn-quiet');
  rec.books.import = await probe(page, "导入旧稿", 'button.btn-ghost:has-text("导入旧稿")');
  rec.books.new = await probe(page, "新建小说", '.books-bar .btn-primary');
  rec.books.card = await probe(page, "书卡", '.book-card');
  rec.books.newTile = await probe(page, "新建卡", '.book-tile-new');
  rec.books.cardDelete = await probe(page, "书卡删除", '.book-card .tool-btn');
  await shot(page, "books");
  await page.locator('.books-bar .btn-primary').click(); await page.waitForTimeout(400);
  rec.books.dlgInput = await probe(page, "书名输入", '#bname');
  rec.books.dlgCreate = await probe(page, "创建", '.dlg .btn-primary');
  rec.books.dlgCancel = await probe(page, "取消", '.dlg .btn-quiet');
  await shot(page, "books_dialog");
  await page.keyboard.press("Escape"); await page.waitForTimeout(300);

  // 任务
  await page.goto(`${BASE}/tasks`, { waitUntil: "networkidle" }); await page.waitForTimeout(900);
  rec.tasks.backIcon = await probe(page, "返回图标", '.tool-btn[title="回到书架"]');
  rec.tasks.backLink = await probe(page, "回到书架", 'a.btn-ghost:has-text("回到书架")');
  rec.tasks.refresh = await probe(page, "刷新", 'button.btn-ghost:has-text("刷新")');
  rec.tasks.row = await probe(page, "任务行", '.task-item');
  await shot(page, "tasks");

  // 工作台
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await page.waitForTimeout(1800);
  const ch = page.locator(".chapter-row").first();
  if (await ch.count()) { await ch.click(); await page.waitForTimeout(1400); }
  rec.workspace.sidebar.push(...await probeAll(page, "tab", ".sidebar-tab"));
  rec.workspace.sidebar.push(await probe(page, "搜索章节", ".search-field"));
  rec.workspace.sidebar.push(await probe(page, "新建(加号)", ".plus-btn"));
  rec.workspace.sidebar.push(...await probeAll(page, "lbtn", ".sidebar .lbtn, aside .lbtn"));
  rec.workspace.sidebar.push(...await probeAll(page, "toolbtn", ".sidebar .tool-btn, aside .tool-btn"));
  rec.workspace.sidebar.push(await probe(page, "章节行", ".chapter-row"));
  rec.workspace.sidebar.push(await probe(page, "章节操作", ".chapter-row .tool-btn"));
  await shot(page, "ws_sidebar");

  rec.workspace.header.push(...await probeAll(page, "topbar", ".topbar-btn", (m) => m.title || m.aria || "icon"));
  rec.workspace.header.push(...await probeAll(page, "mode", ".mode-pill", (m) => m.aria || m.text));
  rec.workspace.header.push(await probe(page, "保存", "header .btn-primary"));
  await shot(page, "ws_header");

  rec.workspace.chapterBar.push(...await probeAll(page, "abtn", ".abtn", (m) => m.aria || m.text));
  rec.workspace.footer.push(...await probeAll(page, "bbtn", ".statusbar .bbtn", (m) => m.title || m.text));
  await shot(page, "ws_footer");

  // 设置
  await page.locator('button[title="设置"]').click(); await page.waitForTimeout(1500);
  rec.settings.open = (await page.locator(".dlg").count()) > 0;
  rec.settings.selects = await probeAll(page, "select", ".dlg select", (m) => m.aria || "select");
  rec.settings.inputs = await probeAll(page, "temp", ".dlg input.field-xs", (m) => m.aria || m.title || "input");
  rec.settings.add = await probe(page, "添加自定义模型", '.dlg button.btn-ghost:has-text("添加")');
  rec.settings.cancel = await probe(page, "取消", ".dlg-foot .btn-quiet");
  rec.settings.save = await probe(page, "保存", ".dlg-foot .btn-primary");
  await shot(page, "settings");
  await page.keyboard.press("Escape"); await page.waitForTimeout(300);
  rec.overflow = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth, ok: document.documentElement.scrollWidth <= document.documentElement.clientWidth }));
  report.viewports[vp.w] = rec;
  console.log("done", vp.w, "controls", rec.workspace.sidebar.length + rec.workspace.header.length + rec.workspace.chapterBar.length);
  await ctx.close();
}
fs.writeFileSync(`${OUT}/r3b_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log("OK ->", `${OUT}/r3b_metrics.json`);
await browser.close();
