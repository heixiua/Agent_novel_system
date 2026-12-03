import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { IconClose, IconDoc } from "@/components/icons";

/**
 * 全书档案弹窗（照马良目录工具行「全书档案」实测 2026-12-01）
 *
 * 马良实测：3 tab `现状` / `随章变化` / `数值`
 *   说明「档案员按正文整理的各角色、设定：现在怎样、随章怎么变、数值账。点名字看那份档案。」
 *   空态「书里的角色、设定还没有档案，写完一章后档案员会自动整理。」
 * 数据复用后端 build_whole_archive（逐角色 build_character_archive 聚合，不新造）。
 */
type Row = { subject: string; tag: string; text: string; source: string };

export function WholeArchivePanel({ bookId, onClose }: { bookId: string; onClose: () => void }) {
  const [tabs, setTabs] = useState<Record<string, Row[]>>({});
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [sources, setSources] = useState<string[]>([]);
  const [active, setActive] = useState("现状");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [origin, setOrigin] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);

  useEffect(() => {
    setOrigin({ x: Math.max(20, (window.innerWidth - 700) / 2), y: 70 });
    let alive = true;
    (async () => {
      try {
        const r = await api.getWholeArchive(bookId);
        if (!alive) return;
        setTabs(r.tabs ?? {});
        setCounts(r.counts ?? {});
        setSources(r.sources ?? []);
        // 默认落到第一个非空 tab
        const first = ["现状", "随章变化", "数值"].find((k) => (r.counts?.[k] ?? 0) > 0);
        if (first) setActive(first);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "加载失败");
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, [bookId]);

  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!drag.current) return;
      setOrigin({ x: e.clientX - drag.current.dx, y: e.clientY - drag.current.dy });
    };
    const up = () => { drag.current = null; document.body.style.cursor = ""; };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, []);

  const tabNames = ["现状", "随章变化", "数值"];
  const rows = tabs[active] ?? [];

  return (
    <div
      className="fixed flex flex-col overflow-hidden"
      style={{
        left: Math.min(origin.x, Math.max(12, window.innerWidth - Math.min(700, window.innerWidth - 24) - 12)),
        top: origin.y, width: "min(700px, calc(100vw - 24px))", maxHeight: "84dvh",
        background: "rgb(255 254 252)", borderRadius: 12,
        border: "1px solid rgba(51,52,56,.14)", boxShadow: "0 16px 48px rgba(51,52,56,.18)", zIndex: 60,
      }}
    >
      {/* 顶栏（拖动区） */}
      <div
        className="flex shrink-0 items-center gap-2 px-4 py-2.5"
        style={{ borderBottom: "1px solid rgb(238 236 230)", cursor: "grab" }}
        onMouseDown={(e) => { drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y }; document.body.style.cursor = "grabbing"; }}
      >
        <IconDoc size={15} />
        <span className="text-[15px] font-medium" style={{ color: "rgb(51 52 56)" }}>全书档案</span>
        <span className="text-2xs text-ink-3">档案员按正文整理 · 点名字看那份档案</span>
        <div className="ml-auto">
          <button className="tool-btn" title="关闭" onClick={onClose}><IconClose size={14} /></button>
        </div>
      </div>

      {/* 3 tab */}
      <div className="flex shrink-0 gap-4 border-b border-line px-4 py-2">
        {tabNames.map((k) => (
          <button key={k} onClick={() => setActive(k)}
            className={"border-b-2 pb-0.5 text-xs transition-colors " +
              (active === k ? "border-accent font-medium text-accent" : "border-transparent text-ink-3")}>
            {k}{counts[k] ? ` (${counts[k]})` : ""}
          </button>
        ))}
      </div>

      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {loading ? (
          <p className="text-xs text-ink-3">加载中…</p>
        ) : rows.length === 0 ? (
          <p className="text-xs leading-relaxed text-ink-3">
            书里的角色、设定还没有档案。写完一章后档案员会自动整理，老书可以在助手里点「整理全书档案」。
          </p>
        ) : (
          <ul className="space-y-2">
            {rows.map((r, i) => (
              <li key={`${r.subject}-${i}`} className="rounded-md bg-line/30 px-3 py-2">
                <div className="mb-1 flex items-center gap-2">
                  <span className="text-xs font-medium text-accent">{r.subject}</span>
                  <span className="rounded bg-input px-1.5 py-0.5 text-2xs text-ink-3">{r.tag}</span>
                </div>
                <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink-2">{r.text}</p>
                <p className="mt-1 text-2xs text-ink-3">来源：{r.source}</p>
              </li>
            ))}
          </ul>
        )}
      </div>

      {sources.length > 0 && (
        <div className="shrink-0 border-t border-line px-4 py-2 text-2xs text-ink-3">
          数据来源：{sources.join("、")}
        </div>
      )}
    </div>
  );
}
