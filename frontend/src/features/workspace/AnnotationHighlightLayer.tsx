import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import type { RefObject } from "react";

import type { ManuscriptAnnotation } from "@/api/types";

type Range = { start: number; end: number; strong: boolean; idx: number; kind: string };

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

const DANGER = "164 67 80";

/**
 * P2 旁注高亮层（阶段AU · C3）：叠在正文 textarea 下方视角、只画淡底 + 细虚线，
 * 不改字、不挡输入、不挡点击（点击定位走右侧旁注小标）。
 *
 * 对齐方式与 ReviewHighlightLayer 相同：复制 textarea 的 computed style，
 * 用 textarea.scrollTop 同步滚动。只画 located 且区间合法的项。
 */
export function AnnotationHighlightLayer({
  text,
  annotations,
  activeIssue,
  textareaRef,
}: {
  text: string;
  annotations: ManuscriptAnnotation[];
  activeIssue: number | null;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
}) {
  const layerRef = useRef<HTMLDivElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);

  const ranges = useMemo(() => {
    if (!text) return [] as Range[];
    const found: Range[] = [];
    for (const a of annotations) {
      if (a.located === false) continue;
      const s = Math.max(0, Math.min(a.pos_start, text.length));
      const e = Math.max(0, Math.min(a.pos_end, text.length));
      if (e <= s) continue;
      found.push({
        start: s,
        end: e,
        strong: activeIssue != null && a.issue_index === activeIssue,
        idx: a.issue_index,
        kind: a.kind,
      });
    }
    found.sort((a, b) => a.start - b.start || (a.strong === b.strong ? 0 : a.strong ? -1 : 1));
    const out: Range[] = [];
    for (const r of found) {
      const last = out[out.length - 1];
      if (!last || r.start >= last.end) out.push(r);
      else if (r.strong && !last.strong) out[out.length - 1] = r;
    }
    return out;
  }, [text, annotations, activeIssue]);

  useLayoutEffect(() => {
    const ta = textareaRef.current;
    const layer = layerRef.current;
    if (!ta || !layer) return;
    const cs = getComputedStyle(ta);
    for (const key of COPY_STYLE) layer.style.setProperty(key, cs.getPropertyValue(key));
    const borderX = (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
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
    const out: (string | { t: string; strong: boolean; k: number; idx: number; kind: string })[] = [];
    let pos = 0;
    ranges.forEach((r, i) => {
      if (r.start > pos) out.push(text.slice(pos, r.start));
      out.push({ t: text.slice(r.start, r.end), strong: r.strong, k: i, idx: r.idx, kind: r.kind });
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
              data-annotation-idx={n.idx}
              title={n.kind}
              style={{
                background: `rgb(${DANGER} / ${n.strong ? 0.2 : 0.08})`,
                color: "transparent",
                borderRadius: 2,
                borderBottom: `1px dashed rgb(${DANGER} / ${n.strong ? 0.8 : 0.55})`,
                boxDecorationBreak: "clone",
                WebkitBoxDecorationBreak: "clone",
                padding: "1px 0",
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