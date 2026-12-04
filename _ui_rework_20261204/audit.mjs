/**
 * 墨案全站 UI 实测脚本（真实浏览器 + 真实后端）。
 * 用法：node audit.mjs <label> [viewportFilter]
 * 输出：_ui_rework_20261204/artifacts/<label>_<w>x<h>_<page>.png + <label>_metrics.json
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const label = process.argv[2] || "run";
const filter = process.argv[3] || "";

const VPS = [
  { w: 1366, h: 768 },
  { w: 1920, h: 1080 },
  { w: 2560, h: 1440 },
].filter((v) => !filter || filter === `${v.w}`);

fs.mkdirSync(OUT, { recursive: true });

const PWD_CANDIDATES = ["Review#20261204", "aWjPpaAfbAWG4fJs"];

const browser = await chromium.launch({
  headless: true,
  executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
});

const report = { label, when: new Date().toISOString(), viewports: {} };

/** 页面上的通用测量 */
async function measure(page) {
  return page.evaluate(() => {
    const g = (sel, prop) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return { sel, ...prop.reduce((a, p) => ({ ...a, [p]: s[p] }), {}), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const de = document.documentElement;
    return {
      scroll: { scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, scrollHeight: de.scrollHeight, clientHeight: de.clientHeight },
      topbar: g("header", ["height", "fontSize"]),
      modeBtn: g(".mode-pill", ["fontSize", "height", "borderRadius"]),
      topbarBtn: g(".topbar-btn", ["width", "height", "borderRadius"]),
      aside: g(".wb-aside", ["width", "fontSize"]),
      sidebarTab: g(".sidebar-tab", ["fontSize", "height"]),
      abtn: g(".abtn", ["fontSize", "height", "borderRadius"]),
      bbtn: g(".bbtn", ["fontSize", "height"]),
      lbtn: g(".lbtn", ["fontSize", "height"]),
      prose: (() => {
        const el = document.querySelector("textarea.prose-read");
        if (!el) return null;
        const s = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return { fontSize: s.fontSize, lineHeight: s.lineHeight, bg: s.backgroundColor, border: s.borderTopWidth, radius: s.borderRadius, w: Math.round(r.width), h: Math.round(r.height), pad: s.padding };
      })(),
      primaryBtn: g(".btn-primary", ["fontSize", "height", "borderRadius", "backgroundColor"]),
      ghostBtn: g(".btn-ghost", ["fontSize", "height", "borderRadius", "backgroundColor"]),
      dialog: g('[role="dialog"]', ["width", "height", "borderRadius"]),
      field: g(".moan-ui input:not([type=checkbox])", ["fontSize", "height", "borderRadius", "backgroundColor"]),
      bodyFont: getComputedStyle(document.body).fontSize,
    };
  });
}

async function shot(page, name) {
  const p = `${OUT}/${label}_${page.__vp}_${name}.png`;
  await page.screenshot({ path: p, fullPage: false });
  return p;
}

/** 关掉任何浮层：先 Esc，再点遮罩角落兜底（记录 Esc 是否生效） */
const escLog = [];
async function closePopovers(page) {
  const info = await page.evaluate(() => {
    const d = document.querySelector('[role="dialog"]');
    return {
      n: document.querySelectorAll('[role="dialog"], .menu-pop, .ctx-menu, .fixed.inset-0').length,
      label: d?.getAttribute("aria-label") || d?.className || document.querySelector(".menu-pop, .ctx-menu, [role=menu]")?.getAttribute("role") || "menu",
    };
  });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);
  const afterEsc = await page.evaluate(() => document.querySelectorAll('[role="dialog"], .menu-pop, .ctx-menu, .fixed.inset-0').length);
  if (afterEsc > 0) {
    await page.mouse.click(3, 300);
    await page.waitForTimeout(250);
  }
  const after = await page.evaluate(() => document.querySelectorAll('[role="dialog"], .menu-pop, .ctx-menu, .fixed.inset-0').length);
  escLog.push({ vp: page.__vp, panel: info.label, opened: info.n, afterEsc, after, escWorked: info.n > 0 && afterEsc === 0 });
  return { afterEsc, after, escWorked: info.n > 0 && afterEsc === 0 };
}

async function login(page) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  for (const pwd of PWD_CANDIDATES) {
    await ins.nth(0).fill("admin");
    await ins.nth(1).fill(pwd);
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(1200);
    if (!page.url().includes("/login")) return true;
    // 清错误再试
    await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  }
  return false;
}

for (const vp of VPS) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.__vp = `${vp.w}x${vp.h}`;
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { vp, pages: {}, consoleErrors: errors };

  // 1. 登录页
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.waitForTimeout(400);
  rec.pages.login = await measure(page);
  rec.pages.login.formBox = await page.evaluate(() => {
    const f = document.querySelector("form");
    if (!f) return null;
    const s = getComputedStyle(f);
    const r = f.getBoundingClientRect();
    return { w: Math.round(r.width), h: Math.round(r.height), maxWidth: s.maxWidth };
  });
  await shot(page, "login");

  const ok = await login(page);
  rec.loginOk = ok;
  if (!ok) { report.viewports[vp.w] = rec; await ctx.close(); continue; }

  // 2. 书架
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForTimeout(700);
  rec.pages.books = await measure(page);
  await shot(page, "books");

  // 3. 新建小说表单
  const newBtn = page.locator('button:has-text("新建小说")').first();
  if (await newBtn.count()) {
    await newBtn.click();
    await page.waitForTimeout(350);
    rec.pages.newbook = await measure(page);
    rec.pages.newbook.form = await page.evaluate(() => {
      const el = document.querySelector("form.dlg") || document.querySelector('[role="dialog"] form');
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, bg: s.backgroundColor, shadow: s.boxShadow };
    });
    await shot(page, "newbook");
    const cancelBtn = page.locator('button:has-text("取消")').first();
    if (await cancelBtn.count()) await cancelBtn.click().catch(() => {});
    await page.waitForTimeout(200);
  }

  // 4. 工作台
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1000);
  rec.pages.workspace = await measure(page);
  await shot(page, "workspace");

  // 4b. 打开第一章
  const chapterRow = page.locator(".chapter-row").first();
  if (await chapterRow.count()) {
    await chapterRow.click();
    await page.waitForTimeout(1200);
    rec.pages.chapter = await measure(page);
    await shot(page, "chapter");
  }

  // 5. Aa 排版面板
  const aa = page.locator('button:has-text("Aa")').first();
  if (await aa.count()) {
    await aa.click();
    await page.waitForTimeout(450);
    rec.pages.aa = await measure(page);
    rec.pages.aa.panel = await page.evaluate(() => {
      const el = document.querySelector(".ph-glass") || document.querySelector('[role="dialog"]');
      if (!el) return null;
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, cls: el.className };
    });
    rec.pages.aa.knobs = await page.evaluate(() => {
      const ks = [...document.querySelectorAll(".ph-knob")];
      return { count: ks.length, rects: ks.map((k) => { const r = k.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; }) };
    });
    await shot(page, "aa");
    await closePopovers(page);
  }

  // 6. 模式菜单
  const modeBtn = page.locator('header button:has-text("模式")').first();
  if (await modeBtn.count()) {
    await modeBtn.click();
    await page.waitForTimeout(350);
    rec.pages.modeMenu = await page.evaluate(() => {
      const el = document.querySelector(".menu-pop, .ctx-menu, [role=menu]") || document.querySelector(".ph-glass");
      if (!el) return null;
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, items: el.querySelectorAll("[role=menuitem],button").length, itemH: Math.round((el.querySelector("button")?.getBoundingClientRect().height) || 0), fontSize: s.fontSize };
    });
    await shot(page, "modemenu");
    await closePopovers(page);
  }

  // 7. 工具菜单
  const toolsBtn = page.locator('header button:has-text("工具")').first();
  if (await toolsBtn.count()) {
    await toolsBtn.click();
    await page.waitForTimeout(400);
    rec.pages.tools = await page.evaluate(() => {
      const el = document.querySelector('[role="dialog"]') || document.querySelector(".menu-pop, .ctx-menu, [role=menu]");
      if (!el) return null;
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, items: el.querySelectorAll("button").length };
    });
    await shot(page, "tools");
    await closePopovers(page);
  }

  // 8. 设置面板（顶栏 ⚙）
  const gear = page.locator('header button[title="设置"]').first();
  if (await gear.count()) {
    await gear.click();
    await page.waitForTimeout(600);
    rec.pages.settings = await measure(page);
    rec.pages.settings.dlg = await page.evaluate(() => {
      const el = document.querySelector('[role="dialog"]');
      if (!el) return null;
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, bg: s.backgroundColor, btnCount: el.querySelectorAll("button").length };
    });
    await shot(page, "settings");
    await closePopovers(page);
  }

  // 9. 章节操作菜单（目录行的 ⋯）
  const chRow = page.locator(".chapter-row").first();
  if (await chRow.count()) {
    await chRow.locator(".tool-btn").first().click({ force: true }).catch(() => {});
    await page.waitForTimeout(400);
    rec.pages.chMenu = await page.evaluate(() => {
      const el = document.querySelector(".menu-pop, .ctx-menu, [role=menu]");
      if (!el) return null;
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      const items = [...el.querySelectorAll("button")];
      return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, blur: s.backdropFilter, n: items.length, itemH: items[0] ? Math.round(items[0].getBoundingClientRect().height) : 0, itemFont: items[0] ? getComputedStyle(items[0]).fontSize : null };
    });
    await shot(page, "chmenu");
    await closePopovers(page);
  }

  // 10. 设定卡（点左栏设定条目）
  const assetTab = page.locator('.sidebar-tab:has-text("设定")').first();  if (await assetTab.count()) {
    await assetTab.click();
    await page.waitForTimeout(400);
    const card = page.locator("aside button, .wb-aside button").filter({ hasText: /角色|设定|悬念/ }).nth(0);
    if (await card.count()) {
      await card.click().catch(() => {});
      await page.waitForTimeout(500);
      rec.pages.assetCard = await page.evaluate(() => {
        const el = document.querySelector('[role="dialog"]');
        if (!el) return null;
        const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
        return { w: Math.round(r.width), h: Math.round(r.height), radius: s.borderRadius, bg: s.backgroundColor, btnCount: el.querySelectorAll("button").length, inputCount: el.querySelectorAll("input,textarea,select").length };
      });
      await shot(page, "assetcard");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(250);
    }
  }

  // 10b. 左栏四个 tab 各截一张
  for (const [tabName, file] of [
    ["章纲", "tab_outline"],
    ["目录", "tab_catalog"],
    ["设定", "tab_assets"],
    ["文档", "tab_docs"],
  ]) {
    const t = page.locator(`.sidebar-tab:has-text("${tabName}")`).first();
    if (await t.count()) {
      await t.click().catch(() => {});
      await page.waitForTimeout(450);
      await shot(page, file);
    }
  }

  // 10c. 焦点环 + 内边距（取可见的那个搜索框，按 activeElement 量）
  const search = page.locator(".search-field:visible").first();
  if (await search.count()) {
    await search.focus();
    await page.waitForTimeout(220);
    await shot(page, "focus");
    rec.focusRing = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el) return null;
      const s = getComputedStyle(el);
      const icon = el.parentElement?.querySelector("svg");
      return {
        tag: el.tagName,
        cls: el.className,
        paddingLeft: s.paddingLeft,
        outline: s.outline,
        borderColor: s.borderColor,
        boxShadow: s.boxShadow.slice(0, 90),
        iconRight: icon ? Math.round(icon.getBoundingClientRect().right) : null,
        textLeft: Math.round(el.getBoundingClientRect().left) + parseFloat(s.paddingLeft),
      };
    });
    await search.blur();
  }

  // 11. 任务页
  await page.goto(`${BASE}/tasks`, { waitUntil: "networkidle" });
  await page.waitForTimeout(600);
  rec.pages.tasks = await measure(page);
  await shot(page, "tasks");

  rec.escChecks = escLog.filter((x) => x.vp === page.__vp);
  rec.finalScroll = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
  report.viewports[vp.w] = rec;
  await ctx.close();
}

fs.writeFileSync(`${OUT}/${label}_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(`OK -> ${OUT}/${label}_metrics.json`);
await browser.close();


