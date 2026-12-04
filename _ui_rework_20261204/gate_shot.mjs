/**
 * ChangePasswordGate 证据：有密码文件 / 无密码文件两个分支 + 焦点 computed 复核。
 *
 * 用法：node gate_shot.mjs <label>
 * 前置：隔离库 password_changed=0；无文件分支需先把 首次登录密码.txt 移走。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3";
const label = process.argv[2] || "gate";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const out = { label, when: new Date().toISOString(), viewports: {} };

for (const vp of [{ w: 1366, h: 768 }, { w: 1920, h: 1080 }, { w: 2560, h: 1440 }]) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin");
  await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1600);

  const info = await page.evaluate(() => {
    const d = document.querySelector(".chpw-dlg");
    if (!d) return { found: false };
    const r = d.getBoundingClientRect();
    const head = d.querySelector(".dlg-head")?.getBoundingClientRect();
    const body = d.querySelector(".dlg-body")?.getBoundingClientRect();
    const foot = d.querySelector(".dlg-foot")?.getBoundingClientRect();
    return {
      found: true,
      w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y),
      fits: r.top >= 0 && r.bottom <= window.innerHeight && r.left >= 0 && r.right <= window.innerWidth,
      head: head ? Math.round(head.height) : null,
      body: body ? Math.round(body.height) : null,
      foot: foot ? Math.round(foot.height) : null,
      fields: d.querySelectorAll("input").length,
      footLabels: [...d.querySelectorAll(".dlg-foot button")].map((b) => b.textContent.trim()),
      note: d.querySelector(".chpw-path")?.textContent?.trim() || "",
      noFileBranch: (d.querySelector(".chpw-path")?.textContent || "").includes("未找到"),
      bg: getComputedStyle(d).backgroundColor,
    };
  });
  out.viewports[`${vp.w}x${vp.h}`] = info;
  await page.screenshot({ path: `${OUT}/${label}_${vp.w}x${vp.h}_chpw_gate.png` });

  const first = page.locator("#chpw-old");
  if (await first.count()) {
    await first.click();
    await page.waitForTimeout(400);
    const focus = await first.evaluate((el) => {
      const s = getComputedStyle(el);
      return {
        active: document.activeElement === el,
        borderColor: s.borderColor,
        boxShadow: s.boxShadow,
        paddingLeft: s.paddingLeft,
        height: s.height,
        focusVisible: el.matches(":focus-visible"),
      };
    });
    out.viewports[`${vp.w}x${vp.h}`].focus = focus;
    out.viewports[`${vp.w}x${vp.h}`].focusOk = focus.borderColor === "rgba(52, 84, 71, 0.55)" && focus.boxShadow.includes("rgba(52, 84, 71, 0.13)");
    await page.screenshot({ path: `${OUT}/${label}_${vp.w}x${vp.h}_chpw_focus.png` });
  }
  await ctx.close();
}

fs.writeFileSync(`${OUT}/${label}_metrics.json`, JSON.stringify(out, null, 2), "utf8");
console.log(JSON.stringify(out, null, 2));
await browser.close();
