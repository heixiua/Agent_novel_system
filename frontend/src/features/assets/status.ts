/** 悬念卡状态前缀：从 /assets summary 的「状态：…｜正文」提取，不在卡片里重复正文。 */

const CN_NUM: Record<string, string> = {
  一: "1", 二: "2", 三: "3", 四: "4", 五: "5",
  六: "6", 七: "7", 八: "8", 九: "9", 十: "10",
};

function cnToArabic(s: string): string {
  if (/^\d+$/.test(s)) return s;
  if (s === "十") return "10";
  if (s.length === 2 && s[0] === "十") return `1${CN_NUM[s[1]] ?? ""}`;
  if (s.length === 2 && s[1] === "十") return `${CN_NUM[s[0]] ?? ""}0`;
  return s.split("").map((c) => CN_NUM[c] ?? c).join("");
}

export function suspenseStatus(summary?: string): string {
  const s = String(summary || "").trim();
  const m = /^状态：\s*([^｜|]+)/.exec(s);
  if (!m) return "";
  return m[1]
    .trim()
    .replace(/计划卷([一二三四五六七八九十\d]+)/g, (_all, n: string) => `卷${cnToArabic(n)}`)
    .replace(/\s+/g, " ");
}
