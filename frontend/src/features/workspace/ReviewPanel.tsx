import { useMemo } from "react";

import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";
import type { ReviewItem } from "@/api/types";

const CATS: { i: 0 | 1 | 2; label: string; color: string; soft: string }[] = [
  { i: 0, label: "明确冲突", color: "rgb(var(--danger))", soft: "rgb(var(--danger) / 0.10)" },
  { i: 1, label: "需作者确认", color: "rgb(var(--warn))", soft: "rgb(var(--warn) / 0.12)" },
  { i: 2, label: "表达建议", color: "rgb(var(--accent-2))", soft: "rgb(var(--accent-2) / 0.10)" },
];

export function reviewCatMeta(i: number) {
  return CATS.find((c) => c.i === i) ?? CATS[2];
}

/**
 * 审稿条目只给句子片段；直接框片段会出现半截高亮，用户读不出上下文。
 * 正文以空行分段，这里把命中片段扩到所在段，框住完整语义单元。
 *
 * 注意：扩边只影响“高亮/定位”，不改正文；in_text 仍以 quote/anchor 是否能找到为准。
 */
function paragraphRange(text: string, start: number, end: number): { start: number; end: number } {
  // 不能用 /(?:^|\n\s*\n)([\s\S]*)$/：正则会从 ^ 起匹配整段 before，
  // 结果 start 永远被算成 0，整章每一段都被框一遍。这里直接找最近一个空行。
  const searchFrom = Math.max(0, start - 1);
  const lf = text.lastIndexOf("\n\n", searchFrom);
  const crlf = text.lastIndexOf("\r\n\r\n", searchFrom);
  const head = Math.max(lf, crlf);
  const s = head < 0 ? 0 : head + (text.startsWith("\r\n\r\n", head) ? 4 : 2);
  // 找片段结束后的第一个空行；找不到就框到章末
  const lfEnd = text.indexOf("\n\n", end);
  const crlfEnd = text.indexOf("\r\n\r\n", end);
  const tails = [lfEnd, crlfEnd].filter((n) => n >= 0);
  const e = tails.length ? Math.min(...tails) : text.length;
  return { start: s, end: Math.max(s, e) };
}

export function reviewItemHits(text: string, item: ReviewItem): { start: number; end: number } | null {
  if (!text) return null;
  const quote = (item.quote || "").trim();
  if (quote) {
    const at = text.indexOf(quote);
    if (at >= 0) return paragraphRange(text, at, at + quote.length);
  }
  const anchor = (item.anchor || "").trim();
  if (anchor) {
    const at = text.indexOf(anchor);
    if (at >= 0) return paragraphRange(text, at, Math.min(text.length, at + anchor.length));
  }
  return null;
}

/**
 * AI 审稿侧栏：只读，不自动改正文。
 *
 * 三类按 cat_i 取色；点击条目由父级定位正文并高亮。
 * in_text=false 的条目不硬高亮，只标「原句未在正文定位」。
 */
export function ReviewPanel({
  items,
  activeIdx,
  cats,
  onToggleCat,
  onShowAll,
  onSelect,
  onRun,
  onClose,
  running,
  error,
  warning,
  latency,
  model,
  chars,
}: {
  items: ReviewItem[];
  activeIdx: number | null;
  /** 选中的分类；空集按「全部」处理 */
  cats: Set<number>;
  onToggleCat: (i: 0 | 1 | 2) => void;
  onShowAll: () => void;
  onSelect: (idx: number) => void;
  onRun: () => void;
  onClose: () => void;
  running: boolean;
  error?: string;
  warning?: string;
  latency?: number;
  model?: string;
  chars: number;
}) {
  const counts = useMemo(() => {
    const c = [0, 0, 0];
    for (const it of items) if (it.cat_i >= 0 && it.cat_i <= 2) c[it.cat_i]++;
    return c;
  }, [items]);

  const visible = useMemo(
    () => (cats.size === 0 ? items : items.filter((it) => cats.has(it.cat_i))),
    [items, cats],
  );

  return (
    <div className="scrim z-[63] flex items-center justify-center p-3" onClick={onClose}>
      <div
        className="dlg flex w-[min(680px,calc(100vw-24px))] flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="AI 审稿"
        style={{ maxHeight: "min(720px,88vh)" }}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head flex-wrap">
          <h3 className="dlg-title mr-1">AI 审稿</h3>
          <span className="dlg-sub">只读 · 不改正文</span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-4 py-2">
          <button
            className={"chip" + (cats.size === 0 ? " is-on" : "")}
            onClick={onShowAll}
            title="显示全部三类"
          >
            全部 {items.length}
          </button>
          {CATS.map((c) => (
            <button
              key={c.i}
              className={"chip" + (cats.has(c.i) ? " is-on" : "")}
              onClick={() => onToggleCat(c.i)}
              aria-pressed={cats.has(c.i)}
              style={cats.has(c.i) ? { background: c.soft, borderColor: c.color, color: c.color } : undefined}
            >
              <span className="mr-1 inline-block h-1.5 w-1.5 rounded-full align-middle" style={{ background: c.color }} />
              {c.label} {counts[c.i]}
            </button>
          ))}
          <span className="ml-auto text-2xs text-ink-3">
            {chars > 0 ? `${chars.toLocaleString()} 字` : "正文为空"}
            {latency != null ? ` · ${latency.toFixed(1)}s` : ""}
          </span>
        </div>

        <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
          {running && (
            <div className="flex items-center gap-2 py-4 text-xs text-ink-2">
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-accent" />
              正在审稿…长章可能需要十几秒
            </div>
          )}
          {!running && error && (
            <div className="rounded-md bg-danger/10 px-3 py-2 text-xs leading-relaxed text-danger">{error}</div>
          )}
          {!running && warning && (
            <div className="mb-2 rounded-md px-3 py-2 text-xs leading-relaxed text-ink-2" style={{ background: "rgb(var(--warn) / 0.10)" }}>{warning}</div>
          )}
          {!running && !error && items.length === 0 && (
            <div className="py-8 text-center text-xs text-ink-3">
              {chars <= 0 ? "当前章没有正文，先写一点再审稿。" : "没有发现问题。模型只按三类给结论，不评分。"}
            </div>
          )}
          {!running && !error && visible.length > 0 && (
            <div className="space-y-1.5">
              {visible.map((it) => {
                const meta = reviewCatMeta(it.cat_i);
                const on = activeIdx === it.idx;
                return (
                  <button
                    key={it.idx}
                    className={
                      "w-full rounded-md border px-3 py-2 text-left transition-colors " +
                      (on ? "border-accent/50 bg-accent-soft/60" : "border-line/70 bg-white/45 hover:bg-white/80")
                    }
                    onClick={() => onSelect(it.idx)}
                  >
                    <div className="flex items-start gap-2">
                      <span
                        className="mt-1 inline-block h-2 w-2 shrink-0 rounded-full"
                        style={{ background: meta.color }}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="text-2xs font-medium" style={{ color: meta.color }}>
                            {it.cat || meta.label}
                          </span>
                          {!it.in_text && (
                            <span className="text-2xs text-ink-3">原句未在正文定位，仅列条目</span>
                          )}
                          <span className="ml-auto text-2xs text-ink-3">#{it.idx + 1}</span>
                        </div>
                        <div className="mt-1 whitespace-pre-wrap break-words font-serif text-[13px] leading-relaxed text-ink">
                          {it.quote || "（无原句）"}
                        </div>
                        {it.basis && (
                          <div className="mt-1 text-2xs leading-relaxed text-ink-2">
                            依据：{it.basis}
                          </div>
                        )}
                        {it.suggest && (
                          <div className="mt-0.5 text-2xs leading-relaxed text-ink-3">
                            建议：{it.suggest}
                          </div>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 border-t border-line px-4 py-2.5">
          <button className="btn-primary" onClick={onRun} disabled={running || chars <= 0}>
            {running ? "审稿中…" : items.length ? "重新审稿" : "开始审稿"}
          </button>
          {model && <span className="text-2xs text-ink-3">{model}</span>}
          <span className="ml-auto text-2xs text-ink-3">只定位/高亮，不自动采纳建议</span>
        </div>
      </div>
    </div>
  );
}
