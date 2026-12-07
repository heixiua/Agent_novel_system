import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { OutlineCounts, OutlineItem } from "@/api/types";

/** 大纲分组顺序与中文名（对标旧稿：全局大纲 → 卷 → 章纲） */
const GROUPS: { kind: OutlineItem["kind"]; label: string }[] = [
  { kind: "master", label: "全局大纲" },
  { kind: "volume", label: "卷纲" },
  { kind: "arc", label: "卷弧" },
  { kind: "card", label: "章纲卡" },
  { kind: "detail", label: "细纲" },
  { kind: "worldview", label: "世界观" },
  { kind: "other", label: "其他" },
];

export function OutlinesPanel({
  bookId,
  activeRel,
  onSelect,
}: {
  bookId: string;
  activeRel: string | null;
  onSelect: (item: OutlineItem) => void;
}) {
  const [items, setItems] = useState<OutlineItem[]>([]);
  const [counts, setCounts] = useState<OutlineCounts>({});
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      try {
        const r = await api.listOutlines(bookId);
        if (!alive) return;
        setItems(r.items);
        setCounts(r.counts);
        setErr("");
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "加载失败");
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId]);

  const filtered = q.trim()
    ? items.filter((it) => it.name.includes(q.trim()) || it.rel_path.includes(q.trim()))
    : items;

  const byKind = (k: OutlineItem["kind"]) => filtered.filter((it) => it.kind === k);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="shrink-0 px-3 pb-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索大纲…"
          className="w-full rounded-md border border-line bg-sidebar px-3 py-1.5 text-sm outline-none focus:border-accent"
        />
        <p className="mt-2 px-1 text-xs text-ink-3">
          共 {items.length} 个 · 章纲 {counts.card ?? 0} · 卷纲 {(counts.volume ?? 0) + (counts.arc ?? 0)}
        </p>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
        {err && <p className="px-2 py-2 text-sm text-danger">{err}</p>}
        {loading && <p className="px-2 py-2 text-sm text-ink-3">加载中…</p>}
        {!loading &&
          GROUPS.map((g) => {
            const arr = byKind(g.kind);
            if (!arr.length) return null;
            return (
              <div key={g.kind} className="mb-3">
                <p className="mb-1 px-2 text-xs font-semibold text-ink-3">
                  {g.label} <span className="font-normal">({arr.length})</span>
                </p>
                <ul>
                  {arr.map((it) => (
                    <li key={it.rel_path}>
                      <button
                        onClick={() => onSelect(it)}
                        className={
                          "w-full truncate rounded-md px-2 py-1.5 text-left text-sm transition-colors " +
                          (activeRel === it.rel_path
                            ? "bg-active font-semibold text-ink"
                            : "text-ink-2 hover:bg-line/60")
                        }
                        title={it.rel_path}
                      >
                        {it.name.replace(/\.md$/, "")}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        {!loading && !err && filtered.length === 0 && (
          <p className="px-2 py-3 text-sm text-ink-3">没有匹配的大纲</p>
        )}
      </div>
    </div>
  );
}
