import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { ContextAssembly } from "@/api/types";

/** 装配快照：写这一章到底喂了 AI 什么（字节/缺失/预算） */
export function ContextPanel({ bookId, chapter }: { bookId: string; chapter: number | null }) {
  const [ctx, setCtx] = useState<ContextAssembly | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (chapter == null) {
      setCtx(null);
      return;
    }
    let alive = true;
    (async () => {
      setLoading(true);
      try {
        const r = await api.getContext(bookId, chapter);
        if (alive) {
          setCtx(r);
          setErr("");
        }
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "装配失败");
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, chapter]);

  if (chapter == null) return <p className="text-sm text-ink-3">未选择章节</p>;
  if (loading) return <p className="text-sm text-ink-3">装配中…</p>;
  if (err) return <p className="text-sm text-danger">{err}</p>;
  if (!ctx) return null;

  return (
    <div>
      <div className="mb-3 flex items-baseline gap-3">
        <span className="text-sm font-semibold text-ink">
          {ctx.total_bytes.toLocaleString()} B
        </span>
        <span className="text-xs text-ink-3">预算 {ctx.budget.toLocaleString()} B</span>
        <span className={"text-xs " + (ctx.within_budget ? "text-accent" : "text-danger")}>
          {ctx.within_budget ? "在预算内" : "超预算"}
        </span>
      </div>

      {ctx.missing.length > 0 && (
        <p className="mb-3 rounded-md bg-line/60 px-3 py-2 text-xs text-danger">
          缺：{ctx.missing.join("、")}
        </p>
      )}

      <ul className="space-y-2">
        {ctx.parts.map((p) => (
          <li key={p.label} className="text-sm">
            <div className="flex items-baseline gap-2">
              <span className={p.missing ? "text-ink-3" : "text-ink"}>{p.label}</span>
              <span className={"ml-auto text-xs " + (p.missing ? "text-danger" : "text-ink-3")}>
                {p.missing ? "缺" : `${p.bytes} B`}
              </span>
            </div>
            <p className="mt-0.5 truncate text-xs text-ink-3">{p.source}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
