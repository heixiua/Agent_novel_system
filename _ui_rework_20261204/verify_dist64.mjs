/**
 * dist64 打包体验收：直连 pywebview 壳起的 HTTP 服务（默认 8798），
 * 只做「打包产物能不能把新 UI 跑对」这一件事——生产构建的 CSS 顺序、
 * Tailwind purge 与 dev 不同，必须单独验。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8799";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch({
  headless: true,
  executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
});
const report = { base: BASE, when: new Date().toISOString(), viewports: {} };

for (const vp of [{ w: 1366, h: 768 }, { w: 2560, h: 1440 }]) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const tag = `${vp.w}x${vp.h}`;
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { pages: {}, consoleErrors: errors };
  const shot = async (name) => {
    await page.screenshot({ path: `${OUT}/dist64_${tag}_${name}.png`, fullPage: false });
  };

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.waitForTimeout(400);
  await shot("login");
  const ins = page.locator("input");
  await ins.nth(0).fill("admin");
  await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1500);
  rec.loginOk = !page.url().includes("/login");

  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForTimeout(700);
  await shot("books");
  rec.books = await page.evaluate(() => {
    const de = document.documentElement;
    const g = (sel, props) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return { ...props.reduce((a, p) => ({ ...a, [p]: s[p] }), {}), w: Math.round(r.width), h: Math.round(r.height) };
    };
    return {
      scroll: { sw: de.scrollWidth, cw: de.clientWidth },
      card: g(".book-tile", ["width", "height", "borderRadius"]),
      title: g(".masthead-title", ["fontSize"]),
    };
  });

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  rec.workspace = await page.evaluate(() => {
    const de = document.documentElement;
    const p = document.querySelector("textarea.prose-read");
    const ps = p ? getComputedStyle(p) : null;
    const h = document.querySelector("header");
    return {
      scroll: { sw: de.scrollWidth, cw: de.clientWidth },
      topbar: h ? Math.round(h.getBoundingClientRect().height) : null,
      aside: Math.round((document.querySelector(".wb-aside")?.getBoundingClientRect().width) || 0),
      prose: ps ? { fontSize: ps.fontSize, lineHeight: ps.lineHeight, w: Math.round(p.getBoundingClientRect().width), bg: ps.backgroundColor } : null,
      bodyFont: getComputedStyle(document.body).fontSize,
    };
  });
  await shot("workspace");

  const row = page.locator(".chapter-row").first();
  if (await row.count()) { await row.click(); await page.waitForTimeout(1200); }
  const aa = page.locator('button:has-text("Aa")').first();
  if (await aa.count()) {
    await aa.click();
    await page.waitForTimeout(450);
    rec.aa = await page.evaluate(() => {
      const el = document.querySelector(".ph-glass");
      const ks = [...document.querySelectorAll(".ph-knob")];
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { w: Math.round(r.width), h: Math.round(r.height), knobs: ks.length, knob: ks[0] ? Math.round(ks[0].getBoundingClientRect().width) : 0 };
    });
    await shot("aa");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
  }

  const toolsBtn = page.locator('header button:has-text("工具")').first();
  if (await toolsBtn.count()) {
    await toolsBtn.click();
    await page.waitForTimeout(450);
    rec.tools = await page.evaluate(() => {
      const el = document.querySelector('[role="dialog"]');
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const body = el.querySelector(".tool-sheet");
      return {
        w: Math.round(r.width), h: Math.round(r.height),
        fits: r.bottom <= window.innerHeight,
        scrollable: body ? body.scrollHeight > body.clientHeight + 1 : null,
        items: el.querySelectorAll(".tool-item").length,
      };
    });
    await shot("tools");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
    rec.toolsEsc = await page.evaluate(() => document.querySelectorAll('[role="dialog"]').length);
  }

  // 输入焦点环（生产构建里特异性是否生效）
  const search = page.locator(".search-field:visible").first();
  if (await search.count()) {
    await search.focus();
    await page.waitForTimeout(220);
    rec.focusRing = await page.evaluate(() => {
      const el = document.activeElement;
      const s = getComputedStyle(el);
      return { paddingLeft: s.paddingLeft, borderColor: s.borderColor, shadow: s.boxShadow.slice(0, 80) };
    });
    await shot("focus");
  }

  // 设定卡（打包产物里 .asset-card / dlg 三段式是否生效）
  await page.locator('.sidebar-tab:has-text("设定")').first().click();
  await page.waitForTimeout(450);
  const rowA = page.locator(".asset-row").filter({ hasText: "雾港灯塔" }).first();
  if (await rowA.count()) {
    await rowA.click();
    await page.waitForTimeout(600);
    rec.assetCard = await page.evaluate(() => {
      const el = document.querySelector(".dlg.asset-card");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {
        w: Math.round(r.width), h: Math.round(r.height), y: Math.round(r.y),
        fitsV: r.top >= 0 && r.bottom <= window.innerHeight,
        head: !!el.querySelector(".dlg-head"),
        toolbar: !!el.querySelector(".dlg-toolbar"),
        foot: !!el.querySelector(".dlg-foot"),
        saveVisible: (() => { const b = el.querySelector(".dlg-foot .btn-primary"); if (!b) return false; const br = b.getBoundingClientRect(); return br.bottom <= window.innerHeight; })(),
      };
    });
    await shot("assetcard");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
  }
  rec.finalScroll = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  report.viewports[tag] = rec;
  await ctx.close();
}

await browser.close();
fs.writeFileSync(`${OUT}/dist64_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log("OK ->", `${OUT}/dist64_metrics.json`);

