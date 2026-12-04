import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
const ins = page.locator("input");
await ins.nth(0).fill("admin");
await ins.nth(1).fill("Review#20261204");
await page.locator('button[type="submit"]').first().click();
await page.waitForTimeout(1500);

const result = await page.evaluate(() => {
  const el = document.querySelector("#chpw-old");
  if (!el) return { found: false };
  const read = () => {
    const s = getComputedStyle(el);
    return { borderColor: s.borderColor, boxShadow: s.boxShadow, paddingLeft: s.paddingLeft, outline: s.outlineStyle };
  };
  const before = read();
  el.focus();
  const after = read();
  el.blur();
  el.focus();
  const again = read();
  const rules = [];
  for (const sheet of document.styleSheets) {
    let list;
    try { list = sheet.cssRules; } catch { continue; }
    for (const r of list) {
      if (!r.selectorText) continue;
      if (!/border-color|box-shadow/.test(r.cssText)) continue;
      let hit = false;
      try { hit = el.matches(r.selectorText); } catch { continue; }
      if (hit) rules.push({ sel: r.selectorText, css: r.cssText.slice(0, 220) });
    }
  }
  return {
    found: true,
    inMoanUi: !!el.closest(".moan-ui"),
    className: el.className,
    before, after, again,
    active: document.activeElement === el,
    rules,
  };
});
console.log(JSON.stringify(result, null, 2));
await browser.close();
