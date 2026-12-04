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
await page.locator("#chpw-old").click();
await page.waitForTimeout(300);

const cdp = await page.context().newCDPSession(page);
await cdp.send("DOM.enable");
await cdp.send("CSS.enable");
const { root } = await cdp.send("DOM.getDocument", { depth: -1 });
const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector: "#chpw-old" });
const m = await cdp.send("CSS.getMatchedStylesForNode", { nodeId });
const hits = [];
for (const entry of m.matchedCSSRules || []) {
  const rule = entry.rule;
  const props = (rule.style.cssProperties || []).filter((p) => p.name === "border-color" || p.name === "border" || p.name === "box-shadow");
  if (!props.length) continue;
  hits.push({
    selector: rule.selectorList.text,
    origin: rule.origin,
    props: props.map((p) => `${p.name}: ${p.value}${p.important ? " !important" : ""}`),
    range: rule.style.range,
  });
}
console.log(JSON.stringify({ inline: m.inlineStyle?.cssProperties, hits }, null, 2));
await browser.close();
