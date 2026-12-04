import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";

const BASE = "http://127.0.0.1:5173";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await ctx.newPage();
await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
const ins = page.locator("input");
await ins.nth(0).fill("admin");
await ins.nth(1).fill("Review#20261204");
await page.locator('button[type="submit"]').first().click();
await page.waitForTimeout(1400);
await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
await page.waitForTimeout(1600);
const ch = page.locator(".chapter-row").first();
if (await ch.count()) { await ch.click(); await page.waitForTimeout(1200); }
await page.locator('button:has-text("Aa")').first().click();
await page.waitForTimeout(500);

const out = await page.evaluate(() => {
  const panel = document.querySelector('.ph-glass[role="dialog"]');
  if (!panel) return { err: "no panel" };
  const pr = panel.getBoundingClientRect();
  const ps = getComputedStyle(panel);
  const kids = [...panel.children].map((k) => {
    const r = k.getBoundingClientRect();
    const s = getComputedStyle(k);
    return { cls: k.className.slice(0, 40), h: Math.round(r.height), top: Math.round(r.top), bottom: Math.round(r.bottom), overflowY: s.overflowY, scrollH: k.scrollHeight, clientH: k.clientHeight };
  });
  const save = [...panel.querySelectorAll("span")].find((s) => s.textContent.trim() === "自动保存");
  const sr = save ? save.getBoundingClientRect() : null;
  return {
    vh: window.innerHeight,
    panel: { h: Math.round(pr.height), top: Math.round(pr.top), bottom: Math.round(pr.bottom), pad: ps.padding, overflow: ps.overflow, maxH: ps.maxHeight, box: ps.boxSizing },
    kids,
    saveRow: sr ? { top: Math.round(sr.top), bottom: Math.round(sr.bottom) } : null,
    docScroll: document.documentElement.scrollHeight,
  };
});
console.log(JSON.stringify(out, null, 2));
await browser.close();
