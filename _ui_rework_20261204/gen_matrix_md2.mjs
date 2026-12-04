import fs from "node:fs";
const j = JSON.parse(fs.readFileSync("D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/artifacts3/r3b_metrics.json", "utf8"));
const r = j.viewports["1366"];
const short = (s, n = 70) => (s || "").replace(/\s+/g, " ").slice(0, n);
const nm = (p) => (p.base.title || p.base.aria || p.base.text || p.label || "icon").replace(/\|/g, "/").slice(0, 30);
const row = (p, state, t) => {
  if (!t) return "";
  const bg = t.backgroundColor === "rgba(0, 0, 0, 0)" ? "transparent" : t.backgroundColor;
  const fx = `shadow ${short(t.boxShadow, 56)}${t.outline && t.outline !== "rgb(51, 52, 56) none 3px" && t.outline !== "rgb(92, 93, 97) none 3px" ? `; outline ${t.outline}` : ""}${t.focusVisible ? "; fv=true" : ""}`;
  return `| ${nm(p)} | \`${p.selector}\`${p.index ? ` [${p.index}]` : ""} | ${state} | ${bg} | ${t.color} | ${t.borderColor} | ${fx} |`;
};
const block = (title, arr) => {
  const L = [`## ${title}`, "", "| 控件 | 选择器 | 状态 | 背景 | 文字 | 边框 | 阴影 / 焦点 |", "|---|---|---|---|---|---|---|"];
  for (const p of arr) {
    if (!p) continue;
    if (p.disabled) { L.push(row(p, "disabled", p.base)); continue; }
    L.push(row(p, "base", p.base));
    L.push(row(p, "hover", p.hover));
    L.push(row(p, "focus", p.focus));
  }
  L.push("");
  return L;
};
const L = [];
L.push("# 墨案全站逐控件状态矩阵（2026-12-05）");
L.push("");
L.push("口径：Playwright 真实鼠标 hover（等 250ms 过渡）+ 先按 Tab 建立键盘模态再 `el.focus()`（记录 `:focus-visible`）+ 实际 disabled 元素。数值全部为 `getComputedStyle` 原值，不是从 CSS 推断。");
L.push("");
L.push("- 原始数据：`_ui_rework_20261204/artifacts3/r3b_metrics.json`（1366 / 1920 / 2560 每一档都完整采了一遍）");
L.push("- 补充数据：`r3_metrics.json`（书架卡/任务行/设置首组控件的独立采证，与本文交叉一致）");
L.push("- 截图：`r3b_<WxH>_<region>.png`、`r3_<WxH>_<name>.png`；交付副本在 `交付_20261204/截图_第三轮/`");
L.push("");
L.push("## 三档总览");
L.push("");
L.push("| 视口 | 工作区左栏 | 章头 | 底栏 | 设置下拉/输入 | consoleErrors | 横向溢出 |");
L.push("|---|---|---|---|---|---|---|");
for (const w of ["1366", "1920", "2560"]) {
  const v = j.viewports[w];
  L.push(`| ${w} | ${v.workspace.sidebar.length} 控件 | ${v.workspace.header.length + v.workspace.chapterBar.length} 控件 | ${v.workspace.footer.length} 控件 | ${v.settings.selects.length} / ${v.settings.inputs.length} | ${v.consoleErrors.length} | ${v.overflow.ok ? "无" : "有"} |`);
}
L.push("");
L.push("三档所有可聚焦控件 `focusVisible=true`；两个例外均为设计态：`.chapter-row` 是 `div` 容器（焦点在内部 button，已单独采证），底栏 `写作诊断 0` 是实际 disabled（`opacity .38`、`cursor not-allowed`、`focusVisible=false`）。`写作` 是当前激活 mode-pill，hover 不变色是激活态设计，其余 5 个 pill hover 均变化。");
L.push("");
for (const [t, a] of [
  ["书架（含顶部动作 / 书卡 / 新建弹层）", [...Object.values(r.books)]],
  ["任务页", [...Object.values(r.tasks)]],
  ["工作区 · 左栏", r.workspace.sidebar],
  ["工作区 · 章头 / 顶栏", r.workspace.header],
  ["工作区 · 章头工具条 / 底栏", [...r.workspace.chapterBar, ...r.workspace.footer]],
  ["设置面板", [...r.settings.selects, ...r.settings.inputs, r.settings.add, r.settings.cancel, r.settings.save]],
]) L.push(...block(t, a));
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
L.push("## 已知不适用");
L.push("");
L.push("- `.chapter-row` 是 `div` 容器，键盘焦点落在内部 `button`（整行可点）；已按内部 button 记录。");
L.push("- 书架 `.book-card` 是 `a`，hover 只改阴影，焦点走全局 `a:focus-visible`。");
L.push("- 新建弹层 `#bname` 是 `autoFocus`，base 采样时已是 focus 态，所以 hover 与 focus 同值，不是 hover 失效。");
L.push("- 任务行默认选中首条（`is-on`），hover 只加深内描边 `rgba(52,84,71,.22→.34)`，不换底色。");
fs.writeFileSync("D:/AI sandbox/dsh-sandbox/Replicate_anything/docs/reviews/UI状态矩阵_20261205.md", L.join("\n") + "\n", "utf8");
console.log("rows", L.length);
