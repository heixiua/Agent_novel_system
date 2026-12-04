/**
 * 编辑器设置（章头 Aa / 设置面板共用的一份真源）。
 *
 * 为什么单独一个模块：设置面板要能改、WorkspacePage 要能读（底栏显隐、字数、自动保存），
 * 两处不能各存一份 state。这里用 localStorage + 自定义事件做单一真源：
 *   改 → 写 localStorage → 派发 moan:prefs → WorkspacePage useEditorPrefs 重新读。
 *
 * 只摆真能生效的项：字体、字重、字号、行距、段距、字距、缩进、行宽上限、水平/垂直边距
 * （全部落到 CSS 变量 --prose-*）；显示底部状态栏 / 显示字数 / 显示超字数提醒
 * （落到底栏条件渲染）；自动保存开关与间隔（落到 WorkspacePage 的定时器）。
 * 马良有但我方编辑器不支持的不摆：Vim 模式、行号、当前行高亮、小地图、打字机动画。
 */

export type Typo = {
  font: string; // FONTS 里的 key
  weight: number; // 400 / 500 / 600
  size: number; // px，0 = 跟随视口
  line: number; // 倍数
  para: number; // px
  letter: number; // px
  indent: number; // em
  cap: number; // px，0 = 铺满
  padH: number; // px，0 = 用默认呼吸距
  padV: number; // px
};

export type ViewPrefs = {
  showBottom: boolean; // 底部状态栏
  showWords: boolean; // 底栏总字数
  showWordTip: boolean; // 超 3000 字的提醒条
};

export type SavePrefs = {
  auto: boolean;
  minutes: number; // 1 / 3 / 5 / 10
};

export type Prefs = { typo: Typo; view: ViewPrefs; save: SavePrefs };

export const FONTS: { key: string; label: string; css: string }[] = [
  {
    key: "serif",
    label: "衬线（宋体 / 思源宋体）",
    css: '"Lora", "Noto Serif SC", "Songti SC", "SimSun", "Source Han Serif SC", serif',
  },
  {
    key: "kai",
    label: "楷体（霞鹜文楷 / 楷体）",
    css: '"LXGW WenKai", "Kaiti SC", "KaiTi", "STKaiti", "Noto Serif SC", serif',
  },
  {
    key: "sans",
    label: "黑体（系统无衬线）",
    css: '"Noto Sans SC", "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif',
  },
];

export const DEFAULT_PREFS: Prefs = {
  typo: { font: "serif", weight: 400, size: 0, line: 1.9, para: 12, letter: 0, indent: 2, cap: 0, padH: 0, padV: 10 },
  view: { showBottom: true, showWords: true, showWordTip: true },
  save: { auto: true, minutes: 5 },
};

const KEY = "moan.editor.v2";
const EVT = "moan:prefs";

function clampNum(v: unknown, lo: number, hi: number, dflt: number): number {
  const n = typeof v === "number" && Number.isFinite(v) ? v : dflt;
  return Math.min(hi, Math.max(lo, n));
}

/** 容错读：任何字段坏了都回落到默认值，不让设置面板把界面搞崩 */
export function readPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return DEFAULT_PREFS;
    const o = JSON.parse(raw) as Partial<Prefs>;
    const t = (o.typo ?? {}) as Partial<Typo>;
    const v = (o.view ?? {}) as Partial<ViewPrefs>;
    const s = (o.save ?? {}) as Partial<SavePrefs>;
    return {
      typo: {
        font: FONTS.some((f) => f.key === t.font) ? (t.font as string) : DEFAULT_PREFS.typo.font,
        weight: [400, 500, 600].includes(Number(t.weight)) ? Number(t.weight) : 400,
        size: clampNum(t.size, 0, 32, 0),
        line: clampNum(t.line, 1.2, 3, 1.9),
        para: clampNum(t.para, 0, 48, 12),
        letter: clampNum(t.letter, -1, 4, 0),
        indent: clampNum(t.indent, 0, 4, 2),
        cap: clampNum(t.cap, 0, 2000, 0),
        padH: clampNum(t.padH, 0, 200, 0),
        padV: clampNum(t.padV, 0, 96, 10),
      },
      view: {
        showBottom: v.showBottom !== false,
        showWords: v.showWords !== false,
        showWordTip: v.showWordTip !== false,
      },
      save: {
        auto: s.auto !== false,
        minutes: [1, 3, 5, 10].includes(Number(s.minutes)) ? Number(s.minutes) : 5,
      },
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

/** 把排版写进 CSS 变量（组件树不动，只改变量） */
export function applyPrefs(p: Prefs) {
  const t = p.typo;
  const root = document.documentElement;
  const fontCss = FONTS.find((f) => f.key === t.font)?.css ?? FONTS[0].css;
  root.style.setProperty("--prose-font", fontCss);
  root.style.setProperty("--prose-weight", String(t.weight));
  root.style.setProperty("--prose-size", t.size > 0 ? `${t.size}px` : "clamp(16px, 0.42vw + 10px, 21px)");
  root.style.setProperty("--prose-line", String(t.line));
  root.style.setProperty("--prose-para", `${t.para}px`);
  root.style.setProperty("--prose-letter", `${t.letter}px`);
  root.style.setProperty("--prose-indent", `${t.indent}em`);
  root.style.setProperty("--prose-width", t.cap > 0 ? `${t.cap}px` : "100%");
  root.style.setProperty("--prose-pad-v", `${t.padV}px`);
  if (t.padH > 0) {
    root.style.setProperty("--prose-pad-l", `${t.padH}px`);
    root.style.setProperty("--prose-pad-r", `${t.padH}px`);
  } else {
    root.style.removeProperty("--prose-pad-l");
    root.style.removeProperty("--prose-pad-r");
  }
  // 只有收紧行宽才居中（默认铺满时绝不能 margin-inline:auto，否则章头被挤成一团）
  document.body.dataset.widthCap = t.cap > 0 ? "1" : "0";
}

export function writePrefs(p: Prefs) {
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* 隐私模式写不进去就算了，不影响当前会话生效 */
  }
  applyPrefs(p);
  window.dispatchEvent(new CustomEvent(EVT));
}

export function applySavedPrefs() {
  applyPrefs(readPrefs());
}

export function onPrefsChange(fn: () => void): () => void {
  window.addEventListener(EVT, fn);
  return () => window.removeEventListener(EVT, fn);
}
