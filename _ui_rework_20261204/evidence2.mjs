/**
 * 第二轮补课证据：三张设定卡（编辑/拖拽/折叠）+ Polish/Continue 运行态 +
 * hover/disabled/focus 逐控件测量 + Aa 滚动到底 + 书架 2560 版心。
 *
 * 用法：node evidence2.mjs <label>
 * 输出：_ui_rework_20261204/artifacts2/<label>_<vp>_<name>.png + <label>_metrics.json
 */
import { chromium } from "file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:5173";
const OUT = "D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts2";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const label = process.argv[2] || "r2";

fs.mkdirSync(OUT, { recursive: true });

const VPS = [
  { w: 1366, h: 768 },
  { w: 1920, h: 1080 },
  { w: 2560, h: 1440 },
];

const browser = await chromium.launch({
  headless: true,
  executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
});

const report = { label, when: new Date().toISOString(), base: BASE, viewports: {} };

async function login(page) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  const ins = page.locator("input");
  for (const pwd of ["Review#20261204", "aWjPpaAfbAWG4fJs"]) {
    await ins.nth(0).fill("admin");
    await ins.nth(1).fill(pwd);
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(1300);
    if (!page.url().includes("/login")) return true;
    await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  }
  return false;
}

function shot(page, name) {
  return page.screenshot({ path: `${OUT}/${label}_${page.__vp}_${name}.png` });
}

async function noOverflow(page) {
  return page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    ok: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  }));
}

/** 把一个元素的 computed 关键状态摘出来 */
async function probe(page, sel, props = ["fontSize", "height", "color", "backgroundColor", "borderColor", "boxShadow", "outline", "opacity", "cursor"]) {
  return page.evaluate(
    ({ sel, props }) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return {
        sel,
        w: Math.round(r.width),
        h: Math.round(r.height),
        x: Math.round(r.x),
        y: Math.round(r.y),
        ...props.reduce((a, p) => ({ ...a, [p]: s[p] }), {}),
      };
    },
    { sel, props },
  );
}

async function openAssetsTab(page) {
  const t = page.locator('.sidebar-tab:has-text("设定")').first();
  if (await t.count()) {
    await t.click();
    await page.waitForTimeout(500);
  }
}

async function openRow(page, name) {
  const row = page.locator(".asset-row").filter({ hasText: name }).first();
  if (!(await row.count())) return false;
  await row.click();
  await page.waitForTimeout(700);
  return true;
}

for (const vp of VPS) {
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.__vp = `${vp.w}x${vp.h}`;
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  const rec = { vp, consoleErrors: errors, cards: {}, polish: null, cont: null, aa: null, books: null, states: {} };

  if (!(await login(page))) {
    rec.loginOk = false;
    report.viewports[vp.w] = rec;
    await ctx.close();
    continue;
  }
  rec.loginOk = true;

  // 工作台 + 打开第一章（有正文）
  await page.goto(`${BASE}/books/${BOOK}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1600);
  const ch = page.locator(".chapter-row").first();
  if (await ch.count()) {
    await ch.click();
    await page.waitForTimeout(1500);
  }
  rec.workspaceOverflow = await noOverflow(page);

  await openAssetsTab(page);
  await shot(page, "tab_assets_with_data");

  // ---------- 1. 设定卡 edit / hover / focus / drag / collapsed ----------
  if (await openRow(page, "雾港灯塔")) {
    rec.cards.setting = await page.evaluate(() => {
      const el = document.querySelector(".dlg.asset-card");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const g = (s) => {
        const n = el.querySelector(s);
        if (!n) return null;
        const b = n.getBoundingClientRect();
        return { h: Math.round(b.height), w: Math.round(b.width) };
      };
      return {
        w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y),
        head: g(".dlg-head"), toolbar: g(".dlg-toolbar"), body: g(".dlg-body"), foot: g(".dlg-foot"),
        buttons: el.querySelectorAll("button").length,
        fields: el.querySelectorAll("input,textarea,select").length,
        footLabels: [...el.querySelectorAll(".dlg-foot button")].map((b) => b.textContent.trim()),
        bg: getComputedStyle(el).backgroundColor,
      };
    });
    await shot(page, "card_setting_edit");

    // hover：操作行按钮
    const handoff = page.locator('.asset-card .act-btn:has-text("交给助手")').first();
    if (await handoff.count()) {
      rec.states.actBtnIdle = await probe(page, '.asset-card .act-btn');
      await handoff.hover();
      await page.waitForTimeout(260);
      rec.states.actBtnHover = await page.evaluate(() => {
        const el = [...document.querySelectorAll(".asset-card .act-btn")].find((b) => b.textContent.includes("交给助手"));
        const s = getComputedStyle(el);
        return { bg: s.backgroundColor, color: s.color };
      });
      await shot(page, "state_hover_actbtn");
    }

    // hover：顶部保存按钮
    const saveBtn = page.locator(".asset-card .dlg-foot .btn-primary").first();
    if (await saveBtn.count()) {
      const idleSave = await saveBtn.evaluate((el) => { const s = getComputedStyle(el); return { bg: s.backgroundColor, h: s.height }; });
      await saveBtn.hover();
      await page.waitForTimeout(220);
      rec.states.saveBtn = { idle: idleSave, hover: await saveBtn.evaluate((el) => { const s = getComputedStyle(el); return { bg: s.backgroundColor, color: s.color }; }) };
      await shot(page, "state_hover_save");
    }

    // hover：tab
    const tab2 = page.locator(".asset-card .tab").nth(1);
    if (await tab2.count()) {
      await tab2.hover();
      await page.waitForTimeout(200);
      rec.states.tabHover = await tab2.evaluate((el) => { const s = getComputedStyle(el); return { color: s.color, fontSize: s.fontSize }; });
      await shot(page, "state_hover_tab");
    }

    // focus：名称输入
    const nameInput = page.locator(".asset-card .asset-name-input").first();
    if (await nameInput.count()) {
      await nameInput.click();
      await page.waitForTimeout(220);
      rec.states.nameFocus = await probe(page, ".asset-card .asset-name-input", ["fontSize", "boxShadow", "color", "fontFamily"]);
      await shot(page, "state_focus_name");
    }

    // focus：详述 textarea
    const prose = page.locator(".asset-card .asset-prose-input").first();
    if (await prose.count()) {
      await prose.click();
      await page.waitForTimeout(220);
      rec.states.proseFocus = await probe(page, ".asset-card .asset-prose-input", ["fontSize", "lineHeight", "boxShadow", "backgroundColor"]);
      await shot(page, "state_focus_prose");
    }

    // 卡内 help 弹窗（hover 一条 item 之前先看 help 的结构）
    const helpBtn = page.locator(".asset-card .act-btn-round").first();
    if (await helpBtn.count()) {
      await helpBtn.click();
      await page.waitForTimeout(300);
      rec.states.cardPop = await probe(page, ".card-pop", ["backgroundColor", "borderRadius", "boxShadow", "fontSize"]);
      await shot(page, "state_cardpop_help");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(200);
      if (await page.locator(".card-pop").count()) await page.mouse.click(4, 400);
      await page.waitForTimeout(200);
    }

    // 交接小窗：hover 一项
    const handoffBtn = page.locator(".asset-card .act-btn:has-text(\"交给助手\")").first();
    if (await handoffBtn.count()) {
      await handoffBtn.click();
      await page.waitForTimeout(300);
      const item = page.locator(".card-pop-item").first();
      if (await item.count()) {
        const idle = await item.evaluate((el) => getComputedStyle(el).backgroundColor);
        await item.hover();
        await page.waitForTimeout(200);
        rec.states.popItem = { idle, hover: await item.evaluate((el) => getComputedStyle(el).backgroundColor) };
        await shot(page, "state_hover_popitem");
      }
      await page.keyboard.press("Escape");
      await page.waitForTimeout(220);
      if (await page.locator(".card-pop").count()) await page.mouse.click(4, 400);
      await page.waitForTimeout(200);
    }

    // 拖拽：抓 head 移动 70,40
    const before = await page.evaluate(() => {
      const r = document.querySelector(".dlg.asset-card").getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y) };
    });
    const head = page.locator(".asset-card .dlg-head").first();
    const hb = await head.boundingBox();
    if (hb) {
      await page.mouse.move(hb.x + 120, hb.y + 20);
      await page.mouse.down();
      await page.mouse.move(hb.x + 190, hb.y + 60, { steps: 12 });
      await page.mouse.up();
      await page.waitForTimeout(260);
    }
    const after = await page.evaluate(() => {
      const r = document.querySelector(".dlg.asset-card").getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y) };
    });
    rec.states.drag = { before, after, moved: before.x !== after.x || before.y !== after.y };
    await shot(page, "card_setting_dragged");

    // 折叠：点最小化
    const minBtn = page.locator('.asset-card .asset-win-btns .tool-btn[title*="最小化"]').first();
    if (await minBtn.count()) {
      await minBtn.click();
      await page.waitForTimeout(320);
      rec.states.collapsed = await probe(page, ".asset-collapsed", ["fontSize", "height", "backgroundColor", "boxShadow", "color"]);
      await shot(page, "card_setting_collapsed");
      // 展开回来
      await page.locator(".asset-collapsed").first().click();
      await page.waitForTimeout(300);
    }
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
    rec.states.settingEscClosed = (await page.locator(".dlg.asset-card").count()) === 0;
  }

  // ---------- 2. 角色卡 ----------
  if (await openRow(page, "沈砚舟")) {
    rec.cards.character = await page.evaluate(() => {
      const el = document.querySelector(".dlg.asset-card");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {
        w: Math.round(r.width), h: Math.round(r.height),
        foot: !!el.querySelector(".dlg-foot"),
        footLabels: [...el.querySelectorAll(".dlg-foot button")].map((b) => b.textContent.trim()),
        fields: el.querySelectorAll("input,textarea,select").length,
      };
    });
    await shot(page, "card_character_edit");
    const cMin = page.locator('.asset-card .asset-win-btns .tool-btn[title*="最小化"]').first();
    if (await cMin.count()) {
      await cMin.click();
      await page.waitForTimeout(280);
      await shot(page, "card_character_collapsed");
      await page.locator(".asset-collapsed").first().click();
      await page.waitForTimeout(260);
    }
    await page.keyboard.press("Escape");
    await page.waitForTimeout(280);
    rec.states.characterEscClosed = (await page.locator(".dlg.asset-card").count()) === 0;
  }

  // ---------- 3. 悬念卡 ----------
  if (await openRow(page, "灯塔为何自行亮起")) {
    rec.cards.suspense = await page.evaluate(() => {
      const el = document.querySelector(".dlg.asset-card");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const g = (s) => {
        const n = el.querySelector(s);
        if (!n) return null;
        const b = n.getBoundingClientRect();
        return { h: Math.round(b.height), w: Math.round(b.width) };
      };
      return {
        w: Math.round(r.width), h: Math.round(r.height),
        head: g(".dlg-head"), toolbar: g(".dlg-toolbar"), body: g(".dlg-body"), foot: g(".dlg-foot"),
        footLabels: [...el.querySelectorAll(".dlg-foot button")].map((b) => b.textContent.trim()),
        hasRange: !!el.querySelector('input[type="range"]'),
        fields: el.querySelectorAll("input,textarea,select").length,
      };
    });
    await shot(page, "card_suspense_edit");
    // 强度滑块 focus
    const range = page.locator('.asset-card input[type="range"]').first();
    if (await range.count()) {
      await range.focus();
      await page.waitForTimeout(200);
      rec.states.rangeFocus = await probe(page, '.asset-card input[type="range"]', ["accentColor", "outline", "height"]);
      await shot(page, "state_focus_range");
    }
    const sMin = page.locator('.asset-card .asset-win-btns .tool-btn[title*="最小化"]').first();
    if (await sMin.count()) {
      await sMin.click();
      await page.waitForTimeout(280);
      await shot(page, "card_suspense_collapsed");
      await page.locator(".asset-collapsed").first().click();
      await page.waitForTimeout(260);
    }
    await page.keyboard.press("Escape");
    await page.waitForTimeout(280);
    rec.states.suspenseEscClosed = (await page.locator(".dlg.asset-card").count()) === 0;
  }

  // ---------- 4. 新建设定卡：disabled 证据 ----------
  const addBtn = page.locator('button:has-text("新建设定"), button[title*="新建设定"]').first();
  const reopened = await openRow(page, "雾港灯塔");
  if (reopened) {
    await page.waitForTimeout(400);
    const aiBtn = page.locator('.asset-card .act-btn:has-text("AI 智能补全")').first();
    if (await aiBtn.count()) {
      await aiBtn.click();
      await page.waitForTimeout(320);
      const gen = page.locator('.card-pop .btn-primary:has-text("生成")').first();
      if (await gen.count()) {
        rec.states.disabled = await gen.evaluate((el) => {
          const s = getComputedStyle(el);
          return { disabled: el.disabled, opacity: s.opacity, cursor: s.cursor, bg: s.backgroundColor };
        });
        await shot(page, "state_disabled_generate");
      }
      await page.keyboard.press("Escape");
      await page.waitForTimeout(200);
      if (await page.locator(".card-pop").count()) await page.mouse.click(4, 400);
    }
    await page.waitForTimeout(200);
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
  }

  // ---------- 5. PolishPanel 运行态 ----------
  const tools = page.locator('header button:has-text("工具")').first();
  if (await tools.count()) {
    await tools.click();
    await page.waitForTimeout(400);
    const pol = page.locator('button:has-text("节奏分析")').first();
    if (await pol.count()) {
      await pol.click();
      await page.waitForTimeout(900);
      rec.polish = await page.evaluate(() => {
        const el = document.querySelector(".ph-glass, [role=dialog], .dlg.fixed:not(.asset-card)");
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const body = el.querySelector(".dlg-body") || el;
        return {
          cls: el.className,
          w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y),
          bottomGap: Math.round(window.innerHeight - r.bottom),
          fitsV: r.top >= 0 && r.bottom <= window.innerHeight,
          bodyScroll: body.scrollHeight > body.clientHeight,
          textHead: (el.textContent || "").slice(0, 60),
        };
      });
      await shot(page, "polish_open");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(400);
      if (rec.polish) rec.polish.escClosed = (await page.locator(".ph-glass, [role=dialog], .dlg.fixed:not(.asset-card)").count()) === 0;
      await shot(page, "polish_after_esc");
    }
  }

  // ---------- 6. ContinuePanel 运行态 ----------
  const contBtn = page.locator('button:has-text("续写本章")').first();
  if (await contBtn.count()) {
    await contBtn.click();
    await page.waitForTimeout(900);
    rec.cont = await page.evaluate(() => {
      const el = document.querySelector(".ph-glass, [role=dialog], .dlg.fixed:not(.asset-card)");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {
        cls: el.className,
        w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y),
        bottomGap: Math.round(window.innerHeight - r.bottom),
        fitsV: r.top >= 0 && r.bottom <= window.innerHeight,
        textHead: (el.textContent || "").slice(0, 60),
      };
    });
    await shot(page, "continue_open");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(400);
    if (rec.cont) rec.cont.escClosed = (await page.locator(".ph-glass, [role=dialog], .dlg.fixed:not(.asset-card)").count()) === 0;
    await shot(page, "continue_after_esc");
  }

  // ---------- 7. Aa 面板滚到底 ----------
  const aa = page.locator('button:has-text("Aa")').first();
  if (await aa.count()) {
    await aa.click();
    await page.waitForTimeout(500);
    rec.aa = await page.evaluate(() => {
      const el = document.querySelector(".ph-glass") || document.querySelector("[role=dialog]");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const sc = el.querySelector(".dlg-body") || el;
      return {
        w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y),
        bottomGap: Math.round(window.innerHeight - r.bottom),
        scrollable: sc.scrollHeight > sc.clientHeight,
        scrollH: sc.scrollHeight, clientH: sc.clientHeight,
        savedBtnBefore: !!el.querySelector("button"),
      };
    });
    await shot(page, "aa_top");
    // 滚到底
    await page.evaluate(() => {
      const el = document.querySelector(".ph-glass") || document.querySelector("[role=dialog]");
      const sc = el?.querySelector(".overflow-y-auto, .dlg-body") || el;
      if (sc) sc.scrollTop = sc.scrollHeight;
    });
    await page.waitForTimeout(300);
    rec.aa.afterScroll = await page.evaluate(() => {
      const el = document.querySelector(".ph-glass") || document.querySelector("[role=dialog]");
      const sc = el?.querySelector(".overflow-y-auto, .dlg-body") || el;
      const btns = [...el.querySelectorAll("button")];
      const save = btns.find((b) => /保存|完成|应用/.test(b.textContent));
      const r = save ? save.getBoundingClientRect() : null;
      return {
        scrollTop: sc ? Math.round(sc.scrollTop) : null,
        atBottom: sc ? Math.abs(sc.scrollTop + sc.clientHeight - sc.scrollHeight) < 2 : null,
        saveBtn: save ? { text: save.textContent.trim(), top: Math.round(r.top), bottom: Math.round(r.bottom), visible: r.bottom <= window.innerHeight && r.top >= 0 } : null,
      };
    });
    await shot(page, "aa_scrolled_bottom");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(300);
  }

  // ---------- 8. 书架版心（2560 判据） ----------
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForTimeout(800);
  rec.books = await page.evaluate(() => {
    const shell = document.querySelector(".books-shell") || document.querySelector("main");
    const mast = document.querySelector(".books-masthead, header, h1");
    const grid = document.querySelector(".books-grid, .book-grid");
    const r = shell ? shell.getBoundingClientRect() : null;
    const cs = shell ? getComputedStyle(shell) : null;
    const cards = [...document.querySelectorAll(".book-card")].slice(0, 4).map((c) => {
      const b = c.getBoundingClientRect();
      return { w: Math.round(b.width), h: Math.round(b.height), x: Math.round(b.x) };
    });
    return {
      vw: window.innerWidth,
      shellW: r ? Math.round(r.width) : null,
      shellMaxW: cs ? cs.maxWidth : null,
      shellPad: cs ? cs.padding : null,
      ratio: r ? +(r.width / window.innerWidth).toFixed(3) : null,
      mastheadW: mast ? Math.round(mast.getBoundingClientRect().width) : null,
      cards,
      gridCls: grid ? grid.className : null,
    };
  });
  await shot(page, "books_vp");
  rec.finalOverflow = await noOverflow(page);

  rec.escSummary = {
    polish: rec.polish?.escClosed ?? null,
    continue: rec.cont?.escClosed ?? null,
    setting: rec.states.settingEscClosed ?? null,
    character: rec.states.characterEscClosed ?? null,
    suspense: rec.states.suspenseEscClosed ?? null,
  };
  report.viewports[vp.w] = rec;
  await ctx.close();
}

fs.writeFileSync(`${OUT}/${label}_metrics.json`, JSON.stringify(report, null, 2), "utf8");
console.log(`OK -> ${OUT}/${label}_metrics.json`);
await browser.close();
