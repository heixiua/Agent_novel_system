import { useEffect, useState } from "react";

/**
 * 章头 Aa 排版面板（P0-4）。
 *
 * 马良那一版是 12 套配色 + 字号/字重/行距/段距/首行缩进，
 * 我方只做「真能生效」的六项：字号、行距、段距、字距、首行缩进、正文宽度上限。
 * 全部写 CSS 变量（--prose-*），不动组件树，刷新后由 localStorage 复原。
 * 主题配色（12 套）留 P1：没有配色表之前不摆空按钮。
 */

type Typo = {
  size: number; // px（0 = 跟随视口 clamp）
  line: number; // 倍数
  para: number; // px
  letter: number; // px
  indent: number; // em
  cap: number; // px，0 = 铺满
};

const DEFAULTS: Typo = { size: 0, line: 1.9, para: 12, letter: 0, indent: 2, cap: 0 };
const KEY = "moan.typo.v1";

function read(): Typo {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return DEFAULTS;
    const o = JSON.parse(raw) as Partial<Typo>;
    return { ...DEFAULTS, ...o };
  } catch {
    return DEFAULTS;
  }
}

/** 把排版值刷进 CSS 变量；字号 0 时回落到跟随视口的 clamp */
export function applyTypo(t: Typo) {
  const root = document.documentElement;
  root.style.setProperty("--prose-size", t.size > 0 ? `${t.size}px` : "clamp(16px, 0.42vw + 10px, 21px)");
  root.style.setProperty("--prose-line", String(t.line));
  root.style.setProperty("--prose-para", `${t.para}px`);
  root.style.setProperty("--prose-letter", `${t.letter}px`);
  root.style.setProperty("--prose-indent", `${t.indent}em`);
  root.style.setProperty("--prose-width", t.cap > 0 ? `${t.cap}px` : "100%");
  document.body.dataset.widthCap = t.cap > 0 ? "1" : "0";
}

/** 应用启动时复原上次的排版（在 WorkspacePage 里调一次） */
export function applySavedTypo() {
  applyTypo(read());
}

function Row({ label, value, children }: { label: string; value: string; children: React.ReactNode }) {
  return (
    <label className="flex items-center gap-3 py-1.5">
      <span className="w-[64px] shrink-0 text-xs text-ink-2">{label}</span>
      <span className="flex-1">{children}</span>
      <span className="w-[52px] shrink-0 text-right text-2xs text-ink-3">{value}</span>
    </label>
  );
}

export function TypographyPanel({ onClose }: { onClose: () => void }) {
  const [t, setT] = useState<Typo>(() => read());

  useEffect(() => {
    applyTypo(t);
    try {
      localStorage.setItem(KEY, JSON.stringify(t));
    } catch {
      /* 隐私模式下写不进去就算了，不阻断 */
    }
  }, [t]);

  function set<K extends keyof Typo>(k: K, v: Typo[K]) {
    setT((prev) => ({ ...prev, [k]: v }));
  }

  return (
    <>
      <div className="fixed inset-0 z-[68]" onClick={onClose} />
      <div
        className="fixed right-4 top-[64px] z-[70] w-[320px] rounded-lg border border-line bg-paper p-3 shadow-xl"
        role="dialog"
        aria-label="排版设置"
      >
        <div className="flex items-center pb-1">
          <h3 className="font-serif text-[14px] font-semibold text-ink">排版设置</h3>
          <button
            className="ml-auto rounded px-1.5 text-xs text-ink-3 hover:text-ink"
            onClick={() => setT(DEFAULTS)}
          >
            恢复默认
          </button>
          <button className="ml-2 text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        <Row label="字号" value={t.size > 0 ? `${t.size}px` : "自适应"}>
          <input
            type="range"
            min={0}
            max={28}
            step={1}
            value={t.size}
            onChange={(e) => set("size", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="字号"
          />
        </Row>
        <Row label="行距" value={t.line.toFixed(1)}>
          <input
            type="range"
            min={1.4}
            max={2.6}
            step={0.1}
            value={t.line}
            onChange={(e) => set("line", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="行距"
          />
        </Row>
        <Row label="段距" value={`${t.para}px`}>
          <input
            type="range"
            min={0}
            max={36}
            step={2}
            value={t.para}
            onChange={(e) => set("para", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="段距"
          />
        </Row>
        <Row label="字距" value={`${t.letter}px`}>
          <input
            type="range"
            min={0}
            max={3}
            step={0.5}
            value={t.letter}
            onChange={(e) => set("letter", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="字距"
          />
        </Row>
        <Row label="首行缩进" value={`${t.indent}em`}>
          <input
            type="range"
            min={0}
            max={3}
            step={0.5}
            value={t.indent}
            onChange={(e) => set("indent", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="首行缩进"
          />
        </Row>
        <Row label="行宽上限" value={t.cap > 0 ? `${t.cap}px` : "铺满"}>
          <input
            type="range"
            min={0}
            max={1600}
            step={100}
            value={t.cap}
            onChange={(e) => set("cap", Number(e.target.value))}
            className="w-full accent-[rgb(52,84,71)]"
            aria-label="行宽上限"
          />
        </Row>
        <p className="pt-1 text-2xs text-ink-3">
          默认铺满中间栏、字号跟随屏幕；拖「行宽上限」才会收到指定像素并居中。
        </p>
      </div>
    </>
  );
}
