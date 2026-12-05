/**
 * UI 设计批次（搜索 / 侧栏下沿 / 弹窗下半）开发版验收。
 * 断言点：唯一搜索条、清空与空态、结果数、侧栏下沿、弹窗设置区、无搜索视图不摆假输入框。
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = "http://127.0.0.1:5173";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts_ui5";
fs.mkdirSync(OUT, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe" });
const report = {};

for (const [width, height, suffix] of [[1366, 768, "1366x768"], [2560, 1440, "2560x1440"]]) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  const consoleLogs = [];
  page.on("console", (m) => {
    if (["error", "warning"].includes(m.type())) consoleLogs.push({ type: m.type(), text: m.text() });
  });

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const inputs = page.locator("input");
  await inputs.nth(0).fill("admin");
  await inputs.nth(1).fill("Review#20261204");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForTimeout(800);
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1300);
  await page.locator(".chapter-row").first().click();
  await page.waitForTimeout(900);

  const r = { console: consoleLogs };
  r.layout = {
    sidebar: await page.locator("aside").boundingBox(),
    search: await page.locator(".search-box").first().boundingBox(),
    foot: await page.locator(".sidebar-foot").boundingBox(),
    overflowX: await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth),
  };
  assert(await page.locator(".search-box").count() === 1, `${suffix}: 章节视图应只有一个搜索条`);
  assert(await page.locator(".sidebar-foot").count() === 1, `${suffix}: 缺侧栏下沿`);
  assert(!r.layout.overflowX, `${suffix}: 出现横向溢出`);
  await page.screenshot({ path: `${OUT}/ui5_workspace_${suffix}.png` });

  // 放大镜是一个真按钮：点它把焦点送回输入框
  await page.locator(".search-box-go").click();
  r.searchButtonFocus = await page.locator(".search-box-input").evaluate((el) => document.activeElement === el);
  assert(r.searchButtonFocus, `${suffix}: 搜索按钮未聚焦输入框`);

  await page.keyboard.press("Control+k");
  r.shortcutFocused = await page.locator(".search-box-input").evaluate((el) => document.activeElement === el);
  assert(r.shortcutFocused, `${suffix}: Ctrl+K 未聚焦搜索`);

  await page.locator(".search-box-input").fill("不存在");
  await page.waitForTimeout(150);
  r.emptyTitle = await page.locator(".search-empty-title").innerText();
  assert(r.emptyTitle.includes("没有找到"), `${suffix}: 章节空态未出现`);
  await page.screenshot({ path: `${OUT}/ui5_workspace_empty_${suffix}.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(150);
  assert(await page.locator(".search-box-input").inputValue() === "", `${suffix}: Esc 未清空搜索`);
  assert(await page.locator(".chapter-row").count() > 0, `${suffix}: 清空后章节未回来`);

  await page.locator(".search-box-input").fill("未命名");
  await page.waitForTimeout(150);
  r.chapterResultBar = await page.locator(".search-count-bar").innerText();
  assert(r.chapterResultBar.includes("1"), `${suffix}: 章节结果数不正确`);
  await page.screenshot({ path: `${OUT}/ui5_search_result_${suffix}.png` });
  await page.locator(".search-count-bar button").click();
  await page.waitForTimeout(150);

  // 设定：与章节共用同一个搜索条，面板内不再重复输入框
  await page.locator('.sidebar-tab[title="设定"]').click();
  await page.waitForTimeout(450);
  r.assetSearchCount = await page.locator(".search-box").count();
  r.assetPlaceholder = await page.locator(".search-box-input").getAttribute("placeholder");
  assert(r.assetSearchCount === 1, `${suffix}: 设定面板仍有重复搜索框`);
  assert(r.assetPlaceholder === "搜索设定…", `${suffix}: 设定搜索占位不正确`);
  await page.locator(".search-box-input").fill("沈砚舟");
  await page.waitForTimeout(150);
  r.assetResultBar = await page.locator(".search-count-bar").innerText();
  assert(r.assetResultBar.includes("1"), `${suffix}: 设定结果数不正确`);
  await page.screenshot({ path: `${OUT}/ui5_assets_search_${suffix}.png` });
  await page.locator(".search-box-clear").click();
  await page.waitForTimeout(150);
  await page.locator(".search-box-input").fill("不存在");
  await page.waitForTimeout(150);
  r.assetEmptyTitle = await page.locator(".search-empty-title").innerText();
  r.assetEmptyCountBars = await page.locator(".search-count-bar").count();
  assert(r.assetEmptyTitle.includes("没有找到"), `${suffix}: 设定空态未出现`);
  assert(r.assetEmptyCountBars === 0, `${suffix}: 空态仍重复结果条`);
  await page.screenshot({ path: `${OUT}/ui5_assets_empty_${suffix}.png` });
  await page.locator(".search-empty-action").click();
  await page.waitForTimeout(150);

  // 弹窗下半：小节读数、属性空态、设置列表、开关状态、footer 提示
  await page.locator('button[aria-label="新建设定"]').click();
  await page.waitForTimeout(200);
  await page.locator('.ctx-menu button').filter({ hasText: "新建设定" }).first().click();
  await page.waitForTimeout(450);
  r.modalMetas = await page.locator(".asset-section-meta").allInnerTexts();
  r.attrEmpty = await page.locator(".asset-empty-add").count();
  r.settingList = await page.locator(".asset-setting-list").count();
  r.toggleStates = await page.locator(".ph-pwr-state").allInnerTexts();
  r.footHint = await page.locator(".dlg-foot-note").innerText();
  assert(r.modalMetas.length === 4, `${suffix}: 弹窗小节读数不足`);
  assert(r.attrEmpty === 1, `${suffix}: 核心属性空态缺失`);
  assert(r.settingList === 1, `${suffix}: AI 可见性未成组`);
  assert(r.toggleStates.join("") === "关关", `${suffix}: 开关状态文字异常`);
  assert(r.footHint.includes("Esc"), `${suffix}: footer 未提示 Esc`);
  await page.locator(".dlg-body").evaluate((el) => (el.scrollTop = el.scrollHeight));
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${OUT}/ui5_modal_bottom_${suffix}.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);
  assert(await page.locator(".dlg.asset-card").count() === 0, `${suffix}: Esc 未关闭弹窗`);

  // 文档/章纲没有章节搜索语义：不摆假输入框，但下沿仍在
  await page.locator('.sidebar-tab[title="文档"]').click();
  await page.waitForTimeout(400);
  r.docsSearchCount = await page.locator(".search-box").count();
  r.docsFoot = await page.locator(".sidebar-foot").count();
  assert(r.docsSearchCount === 0, `${suffix}: 文档视图仍摆搜索框`);
  assert(r.docsFoot === 1, `${suffix}: 文档视图缺下沿`);
  await page.screenshot({ path: `${OUT}/ui5_docs_${suffix}.png` });

  await page.locator('.sidebar-tab[title="章纲"]').click();
  await page.waitForTimeout(400);
  r.outlineSearchCount = await page.locator(".search-box").count();
  r.outlineFoot = await page.locator(".sidebar-foot").count();
  assert(r.outlineSearchCount === 0, `${suffix}: 章纲视图仍摆搜索框`);
  assert(r.outlineFoot === 1, `${suffix}: 章纲视图缺下沿`);

  assert(r.console.length === 0, `${suffix}: console 有 ${r.console.length} 条错误/警告`);
  report[suffix] = r;
  await ctx.close();
}

// 减少动效：下沿轨道不再做宽度过渡
const reduced = await browser.newContext({ viewport: { width: 1366, height: 768 }, reducedMotion: "reduce" });
const rp = await reduced.newPage();
await rp.goto(`${BASE}/login`, { waitUntil: "networkidle" });
const ri = rp.locator("input");
await ri.nth(0).fill("admin"); await ri.nth(1).fill("Review#20261204");
await rp.locator('button[type="submit"]').first().click(); await rp.waitForTimeout(700);
await rp.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" }); await rp.waitForTimeout(1200);
await rp.locator(".chapter-row").first().click(); await rp.waitForTimeout(700);
report.reduced = await rp.locator(".sidebar-foot-rail > span").evaluate((el) => getComputedStyle(el).transitionDuration);
await reduced.close();

fs.writeFileSync(`${OUT}/ui5_report.json`, JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
await browser.close();
