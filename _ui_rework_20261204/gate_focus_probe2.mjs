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

const first = page.locator("#chpw-old");
await first.click();
for (const ms of [50, 160, 400, 900]) {
  await page.waitForTimeout(ms);
  const s = await first.evaluate((el) => {
    const c = getComputedStyle(el);
    return { active: document.activeElement === el, border: c.borderTopColor, shadow: c.boxShadow };
  });
  console.log(ms, JSON.stringify(s));
}
await page.screenshot({ path: "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts2/probe_gate_focus.png" });
await browser.close();
