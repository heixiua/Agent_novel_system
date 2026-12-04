#!/usr/bin/env node
/**
 * 假按钮审计：扫 frontend/src 里每个 <button>，找出既没有 onClick、也没有 disabled 的。
 *
 * 判据（对应 docs/plans/按钮接真_PLAN_20261204.md 的 DoD）：
 *   每个可见按钮必须是有真实动作 / 有明确不可用理由 / 不存在。
 *   无 onClick 又无 disabled 的，就是「点了没反应的墙」。
 *
 * 用法：node scripts/audit_buttons.mjs
 * 退出码：0 = 全部有处置；1 = 存在疑似死按钮
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../frontend/src", import.meta.url));
const files = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    const st = statSync(p);
    if (st.isDirectory()) walk(p);
    else if (/\.tsx$/.test(name)) files.push(p);
  }
}
walk(ROOT);

const findings = [];

for (const file of files) {
  const src = readFileSync(file, "utf8");
  const lines = src.split("\n");
  // 逐行定位 <button 开头，再往后拼到闭合的 >
  for (let i = 0; i < lines.length; i++) {
    const li = lines[i];
    const idx = li.indexOf("<button");
    if (idx === -1) continue;
    let attrs = "";
    let j = i;
    let lineText = li.slice(idx);
    while (j < lines.length && !lineText.includes(">")) {
      j++;
      lineText += "\n" + (lines[j] ?? "");
    }
    attrs = lineText.slice(0, lineText.indexOf(">") + 1);
    // 结束标签 </button> 不算
    if (/^<\/button/.test(attrs)) continue;
    const hasClick = /onClick\s*=/.test(attrs);
    const hasDisabled = /disabled\s*=/.test(attrs) || /\bdisabled\b(?!\s*=)/.test(attrs);
    const hasSpread = /\{\s*\.\.\./.test(attrs);
    const hasAriaToggle = /aria-(pressed|expanded|checked)\s*=/.test(attrs);
    if (hasClick || hasDisabled || hasSpread) continue;
    // 误报白名单：
    //  · type="submit" → 由 form onSubmit 承接
    //  · role="separator" → 拖拽分隔条，靠 pointer 事件，不是命令按钮
    if (/type="submit"/.test(attrs)) continue;
    if (/role="separator"/.test(attrs)) continue;
    // 只有 aria-* 没有 onClick 的，仍算死按钮，但标出来便于区分
    findings.push({
      file: relative(ROOT, file).replace(/\\/g, "/"),
      line: i + 1,
      html: attrs.replace(/\s+/g, " ").slice(0, 160),
      ariaOnly: hasAriaToggle,
    });
  }
}

const byFile = new Map();
for (const f of findings) {
  byFile.set(f.file, (byFile.get(f.file) ?? 0) + 1);
}

console.log(`扫描 ${files.length} 个 tsx，疑似死按钮 ${findings.length} 个\n`);
for (const [file, n] of [...byFile.entries()].sort((a, b) => b[1] - a[1])) {
  console.log(`  ${file}  ×${n}`);
}
console.log("\n明细：");
for (const f of findings) {
  console.log(`  ${f.file}:${f.line}${f.ariaOnly ? " [只有aria]" : ""}\n    ${f.html}`);
}

process.exit(findings.length === 0 ? 0 : 1);
