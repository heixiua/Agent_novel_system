import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import type { RefObject } from "react";

import type { ReviewItem } from "@/api/types";
import { reviewCatMeta, reviewItemHits } from "@/features/workspace/ReviewPanel";

type Range = { start: number; end: number; color: string; line: string; strong: boolean; idx: number };

const COPY_STYLE = [
  "font-family",
  "font-size",
  "font-weight",
  "font-style",
  "line-height",
  "letter-spacing",
  "word-spacing",
  "text-indent",
  "text-align",
  "text-transform",
  "padding-top",
  "padding-right",
  "padding-bottom",
  "padding-left",
  "border-top-width",
  "border-right-width",
  "border-bottom-width",
  "border-left-width",
  "border-top-style",
  "border-right-style",
  "border-bottom-style",
  "border-left-style",
  "box-sizing",
  "white-space",
  "overflow-wrap",
  "word-break",
  "tab-size",
];

/**
 * 审稿高亮层：叠在 textarea 上方，只画半透明底，不挡字、不挡点击。
 *
 * 对齐靠复制 textarea 的 computed style；滚动用 textarea.scrollTop 同步。
 * 只有能定位到正文的条目才画；in_text=false 由侧栏标注，不在这里硬画。
 */
export function ReviewHighlightLayer({
  text,
  items,
  activeIdx,
  cats,
  textareaRef,
}: {
  text: string;
  items: ReviewItem[];
  activeIdx: number | null;
  cats: Set<number>;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
}) {
  const layerRef = useRef<HTMLDivElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);

  const ranges = useMemo(() => {
    if (!text) return [] as Range[];
    const found: Range[] = [];
    for (const it of items) {
      if (cats.size > 0 && !cats.has(it.cat_i)) continue;
      const hit = reviewItemHits(text, it);
      if (!hit) continue;
      const meta = reviewCatMeta(it.cat_i);
      found.push({
        ...hit,
        idx: it.idx,
        color: meta.soft,
        line: meta.color,
        strong: activeIdx === it.idx,
      });
    }
    found.sort((a, b) => a.start - b.start || (a.strong === b.strong ? 0 : a.strong ? -1 : 1));
    // 去掉重叠：优先保留 active，再保留先出现的
    const out: Range[] = [];
    for (const r of found) {
      const last = out[out.length - 1];
      if (!last || r.start >= last.end) out.push(r);
      else if (r.strong && !last.strong) out[out.length - 1] = r;
    }
    return out;
  }, [text, items, cats, activeIdx]);

  useLayoutEffect(() => {
    const ta = textareaRef.current;
    const layer = layerRef.current;
    if (!ta || !layer) return;
    const cs = getComputedStyle(ta);
    for (const key of COPY_STYLE) layer.style.setProperty(key, cs.getPropertyValue(key));
    // textarea 有纵向滚动条时，clientWidth 比 offsetWidth 窄一个滚动条；
    // 高亮层铺满外层容器，必须把这段宽度补到右 padding，否则长段会提前换行、框错行。
    const borderX =
      (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
    const scrollbarW = Math.max(0, ta.offsetWidth - ta.clientWidth - borderX);
    layer.style.paddingRight = `${(parseFloat(cs.paddingRight) || 0) + scrollbarW}px`;
    layer.style.color = "transparent";
    layer.style.background = "transparent";
    layer.style.setProperty("border-color", "transparent");
  }, [textareaRef, text]);

  useEffect(() => {
    const ta = textareaRef.current;
    const inner = innerRef.current;
    if (!ta || !inner) return;
    const sync = () => {
      inner.style.transform = `translateY(${-ta.scrollTop}px)`;
    };
    sync();
    ta.addEventListener("scroll", sync, { passive: true });
    return () => ta.removeEventListener("scroll", sync);
  }, [textareaRef, text]);

  const nodes = useMemo(() => {
    if (!ranges.length) return text;
    const out: (string | { t: string; color: string; line: string; strong: boolean; k: number; idx: number })[] = [];
    let pos = 0;
    ranges.forEach((r, i) => {
      if (r.start > pos) out.push(text.slice(pos, r.start));
      out.push({ t: text.slice(r.start, r.end), color: r.color, line: r.line, strong: r.strong, k: i, idx: r.idx });
      pos = r.end;
    });
    if (pos < text.length) out.push(text.slice(pos));
    return out;
  }, [text, ranges]);

  return (
    <div
      ref={layerRef}
      aria-hidden
      className="pointer-events-none absolute inset-0 z-[1] overflow-hidden"
      style={{ whiteSpace: "pre-wrap", overflowWrap: "break-word" }}
    >
      <div ref={innerRef} style={{ willChange: "transform" }}>
        {(Array.isArray(nodes) ? nodes : [nodes]).map((n, i) =>
          typeof n === "string" ? (
            <span key={i}>{n}</span>
          ) : (
            <mark
              key={i}
              data-review-idx={n.idx}
              style={{
                background: n.color,
                color: "transparent",
                borderRadius: 3,
                // 只画下划线会被误读成“没框住”；这里给完整描边，短句、长段都能看到边界。
                boxShadow: n.strong ? `0 0 0 2px ${n.line}` : `0 0 0 1.5px ${n.line}`,
                boxDecorationBreak: "clone",
                WebkitBoxDecorationBreak: "clone",
                padding: "2px 0",
              }}
            >
              {n.t}
            </mark>
          ),
        )}
      </div>
    </div>
  );
}
