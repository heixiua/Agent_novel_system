import fs from "node:fs";
const j = JSON.parse(fs.readFileSync("D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3/r3_metrics.json", "utf8"));
const v = j.viewports["1366"];
const short = (s, n = 88) => (s || "").replace(/\s+/g, " ").slice(0, n);
const line = (name, sel, state, t) => {
  if (!t) return "";
  const bg = t.backgroundColor === "rgba(0, 0, 0, 0)" ? "transparent" : t.backgroundColor;
  const effect = `shadow ${short(t.boxShadow, 64)}${t.outline && t.outline !== "rgb(51, 52, 56) none 3px" ? `; outline ${t.outline}` : ""}${t.focusVisible ? "; fv=true" : ""}`;
  return `| ${name} | \`${sel}\` | ${state} | ${bg} | ${t.color} | ${t.borderColor} | ${effect} |`;
};
const L = [];
L.push("# 墨案全站逐控件状态矩阵（2026-12-05）");
L.push("");
L.push("口径：Playwright 真实鼠标 hover（等 240ms 过渡）+ 先按 Tab 建立键盘模态再 `el.focus()`（记录 `:focus-visible` 是否命中）+ 实际 disabled 元素。数值全部为 `getComputedStyle` 原值。");
L.push("");
L.push("- 原始数据：`_ui_rework_20261204/artifacts3/r3_metrics.json`（1366 / 1920 / 2560 全量）");
L.push("- 截图：`_ui_rework_20261204/artifacts3/r3_<WxH>_*.png`；交付副本 `_ui_rework_20261204/交付_20261204/截图_第三轮/`");
L.push("");
for (const [cat, title] of [["books", "书架"], ["tasks", "任务页"], ["workspace", "工作台（左栏 / 章头 / 顶栏 / 底栏）"], ["settings", "设置面板"]]) {
  L.push(`## ${title}`);
  L.push("");
  L.push("| 控件 | 选择器 | 状态 | 背景 | 文字 | 边框 | 阴影 / 焦点 |");
  L.push("|---|---|---|---|---|---|---|");
  for (const [k, o] of Object.entries(v[cat])) {
    if (!o || !o.selector) continue;
    if (o.base && o.hover) {
      L.push(line(k, o.selector, "base", o.base));
      L.push(line(k, o.selector, "hover", o.hover));
    } else if (o.focusVisible !== undefined) {
      L.push(line(k, o.selector, "focus", o));
    } else if (o.disabled !== undefined) {
      L.push(line(k, o.selector, "disabled", o));
    }
  }
  L.push("");
}
L.push("## 三张设定卡 / 卡内小窗 / 改密弹窗");
L.push("");
L.push("沿用第二轮证据并在本轮复测（`r2v2_metrics.json`、`gate3_file_metrics.json`、`gate3_nofile_metrics.json`）：");
L.push("");
L.push("| 控件 | 状态 | computed |");
L.push("|---|---|---|");
L.push("| `.act-btn` | hover | bg `rgba(229,226,219,.7)`，文字 `rgb(51,52,56)` |");
L.push("| `.dlg-foot .btn-primary` | hover | bg `rgb(52,84,71)` → `rgb(70,99,86)` |");
L.push("| `.card-pop-item` | hover | bg `rgba(229,226,219,.5)` |");
L.push("| `.card-pop .btn-primary`（AI 生成） | disabled | `disabled=true`，bg `rgb(241,237,228)`，cursor `not-allowed` |");
L.push("| `#chpw-old` | focus | border `rgba(52,84,71,.55)`；shadow `inset 0 1px 2px rgba(72,60,44,.08), 0 0 0 3px rgba(52,84,71,.13)`；padding-left `11px` |");
L.push("| `.card-pop .btn-primary`（可输入时） | focus-visible | outline `2px solid rgba(52,84,71,.55)` |");
L.push("");
L.push("## 不适用 / 口径说明");
L.push("");
L.push("- `.chapter-row` 本身是 `div`，键盘焦点落在其内部 `button`（整行可点区域）；矩阵按内部 button 记录，outline 2px 墨绿、`fv=true`。");
L.push("- 书架 `.book-card` 是 `a`，hover 改阴影，焦点走全局 `a:focus-visible`（outline 2px 墨绿）。");
L.push("- 任务行默认选中首条（`is-on`），hover 只加深内描边 `rgba(52,84,71,.22→.34)`，不换底色。");
L.push("- 新建弹层标题输入框 `autoFocus`，所以它的 base 采样已经是 focus 态；hover 与 focus 同值，非 hover 失效。");
fs.writeFileSync("D:/AI sandbox/dsh-sandbox/Replicate_anything/docs/reviews/UI状态矩阵_20261205.md", L.join("\n") + "\n", "utf8");
console.log("written");
