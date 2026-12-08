import { useEffect, useMemo, useState } from "react";
import { api } from "@/api/client";
import { IconClose, IconRefresh, IconSparkle } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";

type Candidate = {
  kind: string;
  kind_label: string;
  name: string;
  summary: string;
  evidence: string;
  confidence: string;
  chapter: number;
};

const KIND_ORDER = ["character", "place", "item", "org", "event", "concept", "suspense"];

/**
 * 本章设定候选（3A）：LLM 只出候选，机器验原文证据，人勾选后才入库。
 * 不自动写，避免把模型误判的“气氛”变成后续几十章都要遵守的硬设定。
 */
export function AssetExtractDialog({
  bookId,
  chapter,
  onClose,
  onAssetsChanged,
}: {
  bookId: string;
  chapter: number;
  onClose: () => void;
  onAssetsChanged?: () => void;
}) {
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [rejected, setRejected] = useState<string[]>([]);
  const [done, setDone] = useState(false);

  async function run() {
    setLoading(true);
    setErr("");
    setMsg("");
    setRejected([]);
    setDone(false);
    setCandidates(null);
    try {
      const r = await api.extractAssets(bookId, { chapter, maxChars: 12000 });
      const list = r.candidates ?? [];
      setCandidates(list);
      setPicked(new Set(list.map((_, i) => i)));
      setRejected(r.rejected ?? []);
      setMsg(
        list.length
          ? `模型提出 ${r.raw_count ?? list.length} 条，机器校验通过 ${list.length} 条` +
              (r.rejected_count ? `，拒掉 ${r.rejected_count} 条` : "")
          : "本章没有可入库的新设定",
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "提炼失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void run();
    // 只在打开/换章时跑一次；用户点“重新提炼”会显式再调 run
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookId, chapter]);

  async function confirm() {
    if (!candidates) return;
    const chosen = candidates.filter((_, i) => picked.has(i));
    if (!chosen.length) return;
    setSaving(true);
    setErr("");
    try {
      const r = await api.extractAssets(bookId, {
        chapter,
        accept: chosen as unknown as Record<string, unknown>[],
      });
      setMsg(`已入库 ${r.created ?? 0} 条，跳过 ${r.skipped ?? 0} 条`);
      setCandidates(null);
      setPicked(new Set());
      setDone(true);
      onAssetsChanged?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "入库失败");
    } finally {
      setSaving(false);
    }
  }

  function toggle(i: number) {
    setPicked((prev) => {
      const n = new Set(prev);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  }

  const groups = useMemo(
    () =>
      KIND_ORDER.map((kind) => ({
        kind,
        label: candidates?.find((c) => c.kind === kind)?.kind_label ?? kind,
        items: (candidates ?? [])
          .map((c, i) => ({ c, i }))
          .filter(({ c }) => c.kind === kind),
      })).filter((g) => g.items.length > 0),
    [candidates],
  );

  const allPicked = !!candidates?.length && picked.size === candidates.length;

  return (
    <div
      className="fixed inset-0 z-[92] flex items-center justify-center bg-ink/20 px-4"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <EscToClose onClose={onClose} />
      <div
        className="flex max-h-[84vh] w-[700px] max-w-[94vw] flex-col overflow-hidden rounded-lg border border-line bg-paper shadow-xl"
        role="dialog"
        aria-modal="true"
        aria-label={`从第${chapter}章提炼设定候选`}
      >
        <div className="flex shrink-0 items-center gap-2 border-b border-line px-5 py-3">
          <IconSparkle size={15} className="text-accent" />
          <h3 className="text-[15px] font-medium text-ink">从第{chapter}章提炼设定</h3>
          <span className="rounded-full bg-active px-2 py-0.5 text-2xs text-accent">只出候选</span>
          <button onClick={onClose} className="ml-auto tool-btn" aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <p className="mb-3 text-xs leading-relaxed text-ink-3">
            模型只提候选，不会自动写。证据必须是本章原文；编造、重复、类型不符的会被机器拒掉，你勾选确认后才入库。
          </p>

          {loading && (
            <div className="flex items-center gap-2 py-8 text-sm text-ink-3">
              <IconRefresh size={14} className="animate-spin" />
              正在读本章并提炼…
            </div>
          )}

          {!loading && err && (
            <div className="py-4">
              <p className="text-sm text-danger">{err}</p>
              <button
                onClick={() => void run()}
                className="mt-3 rounded-md border border-line px-3 py-1.5 text-sm text-ink-2 hover:bg-line/40"
              >
                重试
              </button>
            </div>
          )}

          {!loading && !err && done && (
            <div className="py-6">
              <p className="text-sm text-ink">{msg}</p>
              <p className="mt-1 text-xs text-ink-3">左侧设定栏已刷新；新设定会进入下一章生成的上下文。</p>
            </div>
          )}

          {!loading && !err && !done && candidates && candidates.length === 0 && (
            <p className="py-6 text-sm text-ink-3">{msg || "本章没有可入库的新设定"}</p>
          )}

          {!loading && !err && !done && groups.length > 0 && (
            <div className="space-y-4">
              {groups.map((g) => (
                <section key={g.kind}>
                  <h4 className="mb-1 flex items-center gap-2 text-xs font-medium text-ink-2">
                    {g.label}
                    <span className="text-2xs font-normal text-ink-3">{g.items.length}</span>
                  </h4>
                  <ul className="divide-y divide-line/60 border-t border-line/60">
                    {g.items.map(({ c, i }) => (
                      <li key={`${c.kind}-${c.name}-${i}`} className="flex items-start gap-2 py-2">
                        <input
                          type="checkbox"
                          checked={picked.has(i)}
                          onChange={() => toggle(i)}
                          className="mt-1 accent-[rgb(var(--accent))]"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="text-sm text-ink">{c.name}</span>
                            <span className="rounded bg-line/50 px-1.5 py-0.5 text-2xs text-ink-3">
                              {c.confidence}
                            </span>
                          </div>
                          <p className="mt-0.5 text-xs leading-relaxed text-ink-2">{c.summary}</p>
                          <p className="mt-0.5 line-clamp-2 text-2xs leading-relaxed text-ink-3">
                            「{c.evidence}」
                          </p>
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}

          {!loading && !err && !done && !!rejected.length && (
            <div className="mt-4 border-t border-line/60 pt-2">
              <p className="text-2xs text-ink-3">机器拒掉 {rejected.length} 条：</p>
              <ul className="mt-1 space-y-0.5">
                {rejected.slice(0, 4).map((x, i) => (
                  <li key={i} className="truncate text-2xs text-ink-3" title={x}>
                    {x}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 border-t border-line px-5 py-2.5">
          {!done && candidates && candidates.length > 0 && (
            <>
              <button
                onClick={() => setPicked(allPicked ? new Set() : new Set(candidates.map((_, i) => i)))}
                className="text-sm text-ink-3 hover:text-ink"
              >
                {allPicked ? "全不选" : "全选"}
              </button>
              <span className="text-2xs text-ink-3">已选 {picked.size} 条</span>
            </>
          )}
          {msg && !done && <span className="text-2xs text-accent">{msg}</span>}
          <div className="ml-auto flex items-center gap-2">
            {!done && (
              <button
                onClick={() => void run()}
                disabled={loading || saving}
                className="rounded-md border border-line px-3 py-1.5 text-sm text-ink-2 hover:bg-line/40 disabled:opacity-40"
              >
                重新提炼
              </button>
            )}
            {done ? (
              <button
                onClick={onClose}
                className="rounded-md bg-ink px-4 py-1.5 text-sm text-white hover:opacity-90"
              >
                关闭
              </button>
            ) : (
              <button
                onClick={() => void confirm()}
                disabled={loading || saving || !candidates || picked.size === 0}
                className="rounded-md bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40"
              >
                {saving ? "入库中…" : `确认入库（${picked.size} 条）`}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
