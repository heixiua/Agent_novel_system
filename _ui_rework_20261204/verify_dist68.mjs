/**
 * dist68 安装版验收：搜索条 / 侧栏下沿 / 弹窗下半。
 * 只读页面，不保存书稿；确认打包内嵌的是新前端而不是旧 dist67。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.VERIFY_BASE || "http://127.0.0.1:8805";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_dist68";
const BOOK = "444467f261844d1d813d25e9b101c52b";
fs.mkdirSync(OUT, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = { base: BASE, when: new Date().toISOString(), viewports: {} };

for (const [width, height, tag] of [[1366, 768, "1366x768"], [2560, 1440, "2560x1440"]]) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  const logs = [];
  page.on("console", (m) => { if (["error", "warning"].includes(m.type())) logs.push({ type: m.type(), text: m.text() }); });
  const r = { console: logs };

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const inputs = page.locator("input");
  await inputs.nth(0).fill("admin");
  await inputs.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(1000);
  assert(!page.url().includes("/login"), `${tag}: 登录失败`);
  r.assets = await page.evaluate(() => ({
    css: [...document.styleSheets].map((s) => s.href).filter(Boolean),
    js: [...document.scripts].map((s) => s.src).filter(Boolean),
  }));

  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  await page.locator(".chapter-row").first().click();
  await page.waitForTimeout(1000);
  r.layout = {
    searchBox: await page.locator(".search-box").first().boundingBox(),
    foot: await page.locator(".sidebar-foot").boundingBox(),
    overflowX: await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth),
  };
  assert(await page.locator(".search-box").count() === 1, `${tag}: 安装版搜索条数量不对`);
  assert(await page.locator(".sidebar-foot").count() === 1, `${tag}: 安装版缺侧栏下沿`);
  assert(!r.layout.overflowX, `${tag}: 安装版横向溢出`);
  await page.screenshot({ path: `${OUT}/dist68_${tag}_workspace.png` });

  await page.locator(".search-box-go").click();
  r.searchButtonFocus = await page.locator(".search-box-input").evaluate((el) => document.activeElement === el);
  await page.keyboard.press("Control+k");
  r.shortcutFocused = await page.locator(".search-box-input").evaluate((el) => document.activeElement === el);
  assert(r.searchButtonFocus, `${tag}: 搜索按钮没聚焦`);
  assert(r.shortcutFocused, `${tag}: Ctrl+K 没聚焦`);

  await page.locator(".search-box-input").fill("不存在");
  await page.waitForTimeout(150);
  r.emptyTitle = await page.locator(".search-empty-title").innerText();
  assert(r.emptyTitle.includes("没有找到"), `${tag}: 安装版空态缺失`);
  await page.screenshot({ path: `${OUT}/dist68_${tag}_empty.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(150);
  assert(await page.locator(".search-box-input").inputValue() === "", `${tag}: Esc 清空失效`);
  await page.locator(".search-box-input").fill("未命名");
  await page.waitForTimeout(150);
  r.resultBar = await page.locator(".search-count-bar").innerText();
  assert(r.resultBar.includes("1"), `${tag}: 结果数不对`);

  await page.locator('.sidebar-tab[title="设定"]').click();
  await page.waitForTimeout(500);
  r.assetSearchBoxCount = await page.locator(".search-box").count();
  r.assetPlaceholder = await page.locator(".search-box-input").getAttribute("placeholder");
  assert(r.assetSearchBoxCount === 1, `${tag}: 设定搜索仍重复`);
  assert(r.assetPlaceholder === "搜索设定…", `${tag}: 设定搜索占位不对`);
  await page.locator(".search-box-input").fill("沈砚舟");
  await page.waitForTimeout(150);
  r.assetResultBar = await page.locator(".search-count-bar").innerText();
  assert(r.assetResultBar.includes("1"), `${tag}: 设定结果数不对`);
  await page.screenshot({ path: `${OUT}/dist68_${tag}_assets_search.png` });
  await page.locator(".search-box-clear").click();
  await page.waitForTimeout(150);

  await page.locator('button[aria-label="新建设定"]').click();
  await page.waitForTimeout(250);
  await page.locator('.ctx-menu button').filter({ hasText: "新建设定" }).first().click();
  await page.waitForTimeout(500);
  r.modalMetas = await page.locator(".asset-section-meta").allInnerTexts();
  r.attrEmpty = await page.locator(".asset-empty-add").count();
  r.settingList = await page.locator(".asset-setting-list").count();
  r.toggleStates = await page.locator(".ph-pwr-state").allInnerTexts();
  r.footHint = await page.locator(".dlg-foot-note").innerText();
  assert(r.modalMetas.length === 4, `${tag}: 弹窗小节读数缺失`);
  assert(r.attrEmpty === 1 && r.settingList === 1, `${tag}: 弹窗下半结构缺失`);
  assert(r.toggleStates.join("") === "关关", `${tag}: 开关状态文字不对`);
  assert(r.footHint.includes("Esc"), `${tag}: footer 提示缺失`);
  await page.locator(".dlg-body").evaluate((el) => (el.scrollTop = el.scrollHeight));
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${OUT}/dist68_${tag}_modal_bottom.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);

  await page.locator('.sidebar-tab[title="文档"]').click();
  await page.waitForTimeout(450);
  r.docsSearchCount = await page.locator(".search-box").count();
  r.docsFoot = await page.locator(".sidebar-foot").count();
  assert(r.docsSearchCount === 0 && r.docsFoot === 1, `${tag}: 文档视图状态不对`);
  assert(r.console.length === 0, `${tag}: console 有 ${r.console.length} 条`);

  report.viewports[tag] = r;
  await ctx.close();
}

fs.writeFileSync(`${OUT}/dist68_metrics.json`, JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
await browser.close();
