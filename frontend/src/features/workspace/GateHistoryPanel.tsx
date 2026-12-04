import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { GateHistory } from "@/api/types";

/**
 * AI 检测历史（P1-B 章节菜单里那一项）。
 *
 * 数据源是书上真实存在的 `evidence/*第NN章*.json`，全量列出、按时间倒序。
 * 没有记录就明说没有 —— 不编造"上次检测通过"。
 */
export function GateHistoryPanel({
  bookId,
  chapter,
  onClose,
}: {
  bookId: string;
  chapter: number;
  onClose: () => void;
}) {
  const [d, setD] = useState<GateHistory | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const r = await api.gateHistory(bookId, chapter);
        if (alive) setD(r);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "读取检测历史失败");
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, chapter]);

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-ink/10"
      onClick={onClose}
      role="dialog"
      aria-label="AI 检测历史"
    >
      <div
        className="w-[min(560px,calc(100vw-24px))] overflow-hidden rounded-lg border border-line bg-paper shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center border-b border-line px-4 py-3">
          <h3 className="font-serif text-[15px] font-semibold text-ink">AI 检测历史</h3>
          <span className="ml-2 text-2xs text-ink-3">第 {chapter} 章</span>
          <button className="ml-auto text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-3">
          {err && <p className="text-xs text-danger">{err}</p>}
          {!d && !err && <p className="text-xs text-ink-3">读取中…</p>}
          {d && d.count === 0 && (
            <p className="text-xs text-ink-2">
              这一章还没有机检记录。跑一次「体检」或「文风检查」后再来看。
            </p>
          )}
          {d && d.count > 0 && (
            <table className="w-full text-2xs">
              <thead className="text-ink-3">
                <tr>
                  <th className="py-1 text-left font-normal">时间</th>
                  <th className="text-left font-normal">结论</th>
                  <th className="text-right font-normal">P0</th>
                  <th className="text-right font-normal">P1</th>
                  <th className="text-right font-normal">P2</th>
                  <th className="pl-2 text-left font-normal">记录文件</th>
                </tr>
              </thead>
              <tbody>
                {d.records.map((r) => (
                  <tr key={r.file} className="border-t border-line/70">
                    <td className="py-1 text-ink-2">
                      {(r.ts || r.mtime || "").slice(0, 19).replace("T", " ")}
                    </td>
                    <td className="text-ink">{r.error ? "读不了" : r.verdict || "无结论"}</td>
                    <td className="text-right text-ink">{r.p0 ?? "—"}</td>
                    <td className="text-right text-ink">{r.p1 ?? "—"}</td>
                    <td className="text-right text-ink">{r.p2 ?? "—"}</td>
                    <td className="max-w-[160px] truncate pl-2 text-ink-3" title={r.file}>
                      {r.file}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="pt-2 text-2xs text-ink-3">
            记录来自书目录下的 evidence/*.json（引擎每次机检落一份）。这里只读不改。
          </p>
        </div>
      </div>
    </div>
  );
}
