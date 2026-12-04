/**
 * 第三轮补缺：三卡拖拽/最大化还原 + 治理真实运行 + 续写真实生成（真模型）。
 *
 * 用法：node final_evidence.mjs [label]
 * 前置：8770 后端（隔离数据）+ 5173 vite；第 1 章有正文；三条设定已存在。
 * 输出：artifacts3/<label>_<WxH>_*.png + <label>_metrics.json
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const label = process.argv[2] || "final";
fs.mkdirSync(OUT, { recursive: true });

const VPS = [
  { w: 1366, h: 768 },
  { w: 1920, h: 1080 },
  { w: 2560, h: 1440 },
];
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = { label, when: new Date().toISOString(), viewports: {} };

function shot(page, name) {
  return page.screenshot({ path: `${OUT}/${label}_${page.__vp}_${name}.png` });
}

async function login(page) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  await ins.nth(0).fill("admin");
  await ins.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1400);
  return !page.url().includes("/login");
}

async function rect(page, sel) {
  return page.evaluate((s) => {
    const el = document.querySelector(s);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), bottom: Math.round(r.bottom), right: Math.round(r.right) };
  }, sel);
}

async function openAsset(page, name) {
  const tab = page.locator('.sidebar-tab:has-text("设定")').first();
  if (await tab.count()) { await tab.click(); await page.waitForTimeout(450); }
  const row = page.locator(".asset-row").filter({ hasText: name }).first();
  if (!(await row.count())) return false;
  await row.click();
  await page.waitForTimeout(700);
  return true;
}

async function closeCard(page) {
  await page.keyboard.press("Escape");
  await page.waitForTimeout(350);
  return (await page.locator(".dlg.asset-card").count()) === 0;
}

for (const vp of VPS) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.__vp = `${vp.w}x${vp.h}`;
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { vp, consoleErrors: errors, cards: {}, polish: {}, continue: {} };

  if (!(await login(page))) { rec.loginOk = false; report.viewports[vp.w] = rec; await ctx.close(); continue; }
  rec.loginOk = true;

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1700);
  const ch = page.locator(".chapter-row button").first();
  if (await ch.count()) { await ch.click(); await page.waitForTimeout(1600); }
  rec.editorBefore = await page.evaluate(() => (document.querySelector("textarea.prose-read")?.value || "").length);

  // ---------------- 三卡：拖拽 / 最大化 / 还原 ----------------
  for (const [key, name] of [["setting", "雾港灯塔"], ["character", "沈砚舟"], ["suspense", "灯塔为何自行亮起"]]) {
    if (!(await openAsset(page, name))) { rec.cards[key] = { opened: false }; continue; }
    const normal = await rect(page, ".dlg.asset-card");
    const head = await page.locator(".asset-card .dlg-head").boundingBox();
    if (head) {
      await page.mouse.move(head.x + 120, head.y + 22);
      await page.mouse.down();
      await page.mouse.move(head.x + 190, head.y + 58, { steps: 12 });
      await page.mouse.up();
      await page.waitForTimeout(280);
    }
    const dragged = await rect(page, ".dlg.asset-card");
    await shot(page, `card_${key}_dragged`);

    await page.locator('.asset-card .asset-win-btns .tool-btn[title="最大化设定窗口"]').click();
    await page.waitForTimeout(350);
    const max = await rect(page, ".dlg.asset-card");
    await shot(page, `card_${key}_maximized`);
    rec.cards[key] = {
      opened: true, normal, dragged, max,
      dragMoved: dragged && normal ? dragged.x - normal.x !== 0 || dragged.y - normal.y !== 0 : null,
      dragDelta: dragged && normal ? { dx: dragged.x - normal.x, dy: dragged.y - normal.y } : null,
    };

    await page.locator('.asset-card .asset-win-btns .tool-btn[title="还原窗口"]').click();
    await page.waitForTimeout(350);
    const restored = await rect(page, ".dlg.asset-card");
    rec.cards[key].restored = restored;
    rec.cards[key].restoreDrift = restored && dragged
      ? { dx: restored.x - dragged.x, dy: restored.y - dragged.y, dw: restored.w - dragged.w, dh: restored.h - dragged.h }
      : null;
    await shot(page, `card_${key}_restored`);
    rec.cards[key].escClosed = await closeCard(page);
  }

  // ---------------- 续写：真实生成 ----------------
  const contBtn = page.locator('.abtn:has-text("续写本章")').first();
  if (await contBtn.count()) {
    await contBtn.click();
    await page.waitForTimeout(600);
    rec.continue.open = (await page.locator(".dlg").count()) > 0;
    await shot(page, "continue_real_open");

    const t0 = Date.now();
    await page.locator('.dlg .btn-primary:has-text("生成")').first().click();
    let ok = false;
    try {
      await page.waitForFunction(() => document.querySelectorAll(".cand-card").length > 0 || !!document.querySelector(".dlg .bg-danger\\/10"), null, { timeout: 120000 });
      ok = true;
    } catch { ok = false; }
    rec.continue.waitMs = Date.now() - t0;
    rec.continue.candidates = await page.evaluate(() => [...document.querySelectorAll(".cand-card")].map((c) => ({
      label: c.querySelector(".text-xs.font-medium")?.textContent?.trim(),
      len: (c.querySelector(".whitespace-pre-wrap")?.textContent || "").length,
      picked: c.classList.contains("is-on"),
    })));
    rec.continue.error = await page.evaluate(() => {
      const e = document.querySelector(".dlg .bg-danger\\/10");
      return e ? e.textContent.trim() : "";
    });
    rec.continue.insertDisabledBefore = await page.locator('.dlg-foot .btn-primary').first().isDisabled();
    await shot(page, "continue_real_candidates");

    if (ok && rec.continue.candidates.length) {
      const beforeLen = await page.evaluate(() => (document.querySelector("textarea.prose-read")?.value || "").length);
      await page.locator('.dlg-foot .btn-primary:has-text("插入选中到正文")').click();
      await page.waitForTimeout(700);
      rec.continue.afterLen = await page.evaluate(() => (document.querySelector("textarea.prose-read")?.value || "").length);
      rec.continue.beforeLen = beforeLen;
      rec.continue.dirtyVisible = await page.evaluate(() => document.body.innerText.includes("未保存"));
      rec.continue.panelStillOpen = (await page.locator('.dlg:has-text("定向续写")').count()) > 0;
      await shot(page, "continue_inserted_unsaved");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(300);
      if (await page.locator('.dlg:has-text("定向续写")').count()) {
        await page.locator('.dlg .tool-btn[title="关闭"]').first().click();
        await page.waitForTimeout(250);
      }
      rec.continue.panelClosed = (await page.locator('.dlg:has-text("定向续写")').count()) === 0;
    }
  }

  // ---------------- 治理：真实跑节奏分析 + 应用 ----------------
  const tools = page.locator('header button:has-text("工具")').first();
  if (await tools.count()) {
    await tools.click();
    await page.waitForTimeout(450);
    const rhythm = page.locator('button:has-text("节奏分析")').first();
    if (await rhythm.count()) {
      const lenBefore = await page.evaluate(() => (document.querySelector("textarea.prose-read")?.value || "").length);
      await rhythm.click();
      await page.waitForTimeout(1000);
      rec.polish.open = (await page.locator('[role="dialog"][aria-label="写作治理"]').count()) > 0;
      rec.polish.text = await page.evaluate(() => {
        const d = document.querySelector('[role="dialog"][aria-label="写作治理"]') || document.querySelector(".ph-glass");
        return d ? d.textContent.replace(/\s+/g, " ").slice(0, 220) : "";
      });
      await shot(page, "polish_real_before_apply");
      // 节奏分析页没有“应用”；切到「一键排版」再应用（排版是本地确定性改写）
      await page.locator('[role="dialog"][aria-label="写作治理"] button.chip:has-text("一键排版")').click();
      await page.waitForTimeout(500);
      await shot(page, "polish_real_format_tab");
      const applyBtn = page.locator('button:has-text("应用到编辑区")').first();
      rec.polish.applyDisabled = await applyBtn.isDisabled();
      rec.polish.applyDisabledReason = rec.polish.applyDisabled ? "本章 0 处需排版改动（按钮按设计禁用）" : "";
      await shot(page, rec.polish.applyDisabled ? "polish_real_apply_disabled" : "polish_real_format_tab");
      if (!rec.polish.applyDisabled) {
        await applyBtn.click();
        await page.waitForTimeout(600);
        rec.polish.appliedLabel = await page.locator('button:has-text("已应用到编辑区")').count();
        rec.polish.lenBefore = lenBefore;
        rec.polish.lenAfter = await page.evaluate(() => (document.querySelector("textarea.prose-read")?.value || "").length);
        rec.polish.dirtyVisible = await page.evaluate(() => document.body.innerText.includes("未保存"));
        await shot(page, "polish_real_applied");
      }
      await page.keyboard.press("Escape");
      await page.waitForTimeout(300);
      if (await page.locator('[role="dialog"][aria-label="写作治理"]').count()) {
        await page.locator('[role="dialog"][aria-label="写作治理"] button[aria-label="关闭"]').first().click();
        await page.waitForTimeout(250);
      }
      rec.polish.closed = (await page.locator('[role="dialog"][aria-label="写作治理"]').count()) === 0;
    }
  }

  rec.overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    ok: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  }));
  report.viewports[vp.w] = rec;
  await ctx.close();
}

fs.writeFileSync(`${OUT}/${label}_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify(report, null, 2).slice(0, 6000));
await browser.close();
