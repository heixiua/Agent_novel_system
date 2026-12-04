import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
const b = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const p = await (await b.newContext({ viewport: { width: 1366, height: 768 } })).newPage();
await p.goto("http://127.0.0.1:5173/login", { waitUntil: "networkidle" });
await p.locator("input").nth(0).fill("admin");
await p.locator("input").nth(1).fill("Review#20261204");
await p.locator('button[type=submit]').first().click();
await p.waitForTimeout(1200);
await p.goto("http://127.0.0.1:5173/books/444467f261844d1d813d25e9b101c52b", { waitUntil: "networkidle" });
await p.waitForTimeout(900);
const info = await p.evaluate(() => {
  const q = (s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); const c = getComputedStyle(e); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), display: c.display, dir: c.flexDirection, align: c.alignItems, pos: c.position, cls: e.className }; };
  return { head: q(".chap-head"), no: q(".chap-no"), title: q(".chap-title"), wrap: q(".chap-head > div"), first: q(".chap-head").children.length };
});
console.log(JSON.stringify(info, null, 1));
await b.close();
