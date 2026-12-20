import { useCallback, useEffect, useState } from "react";
import { api } from "@/api/client";
import type { ContextAssembly, ContextConfig } from "@/api/types";

const FALLBACK_CONFIG: ContextConfig = {
  setting: "full",
  characters: "full",
  suspense: "full",
  outline_scope: "near",
  recent_n: 3,
  from_chapter: 1,
  to_chapter: 1,
};

function normalizeDraft(c?: Partial<ContextConfig>): ContextConfig {
  return { ...FALLBACK_CONFIG, ...(c ?? {}) };
}

const MODE_OPTIONS: { key: "setting" | "characters" | "suspense"; label: string }[] = [
  { key: "setting", label: "设定" },
  { key: "characters", label: "角色" },
  { key: "suspense", label: "悬念" },
];

/** 装配快照：写这一章到底喂了 AI 什么（字节/缺失/预算）+ 写前可配的装配抽屉（默认折叠） */
export function ContextPanel({ bookId, chapter }: { bookId: string; chapter: number | null }) {
  const [ctx, setCtx] = useState<ContextAssembly | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [cfgOpen, setCfgOpen] = useState(false);
  const [draft, setDraft] = useState<ContextConfig>(FALLBACK_CONFIG);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");

  const load = useCallback(async () => {
    if (chapter == null) {
      setCtx(null);
      return null;
    }
    setLoading(true);
    try {
      const r = await api.getContext(bookId, chapter);
      setCtx(r);
      setDraft(normalizeDraft(r.config));
      setErr("");
      return r;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "装配失败");
      return null;
    } finally {
      setLoading(false);
    }
  }, [bookId, chapter]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onSave() {
    if (saving) return;
    setSaving(true);
    setSaveMsg("");
    try {
      await api.saveContextConfig(bookId, draft);
      await load();
      setSaveMsg("已保存，已按新配置重算");
    } catch (e) {
      setSaveMsg(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  if (chapter == null) return <p className="text-sm text-ink-3">未选择章节</p>;
  if (loading && !ctx) return <p className="text-sm text-ink-3">装配中…</p>;
  if (err && !ctx) return <p className="text-sm text-danger">{err}</p>;
  if (!ctx) return null;

  const tokenBudget = ctx.token_budget ?? { default: 60000, model: 60000 };
  const tokensEst = ctx.tokens_est ?? 0;
  const overTokens = ctx.over ?? false;

  return (
    <div>
      <div className="mb-2 flex items-baseline gap-3">
        <span className="text-sm font-semibold text-ink">
          {ctx.total_bytes.toLocaleString()} B
        </span>
        <span className="text-xs text-ink-3">预算 {ctx.budget.toLocaleString()} B</span>
        <span className={"text-xs " + (ctx.within_budget ? "text-accent" : "text-danger")}>
          {ctx.within_budget ? "在预算内" : "超预算"}
        </span>
        <button
          type="button"
          className="ml-auto text-xs text-ink-3 hover:text-ink"
          onClick={() => {
            setCfgOpen((v) => !v);
            setSaveMsg("");
          }}
        >
          {cfgOpen ? "收起配置" : "配置"}
        </button>
      </div>

      <div className="mb-3 flex items-baseline gap-3 text-xs">
        <span className="text-ink-3">
          估算 {tokensEst.toLocaleString()} tok / 上限{" "}
          {Math.min(tokenBudget.default, tokenBudget.model || tokenBudget.default).toLocaleString()} tok
        </span>
        <span className={overTokens ? "text-danger" : "text-accent"}>
          {overTokens ? "超出 token 上限" : "在 token 上限内"}
        </span>
      </div>

      {cfgOpen && (
        <div className="mb-4 space-y-3 border-t border-line pt-3 text-xs">
          {MODE_OPTIONS.map(({ key, label }) => (
            <div key={key} className="flex items-center gap-2">
              <span className="w-14 shrink-0 text-ink-3">{label}</span>
              {(["full", "name_only"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={
                    "rounded-md px-2 py-0.5 " +
                    (draft[key] === m ? "bg-accent text-white" : "bg-line/60 text-ink-3 hover:text-ink")
                  }
                  onClick={() => setDraft((d) => ({ ...d, [key]: m }))}
                >
                  {m === "full" ? "完整" : "仅名称"}
                </button>
              ))}
            </div>
          ))}

          <div className="flex flex-wrap items-center gap-2">
            <span className="w-14 shrink-0 text-ink-3">章纲范围</span>
            <select
              className="rounded-md border border-line bg-paper px-2 py-0.5 text-ink"
              value={draft.outline_scope}
              onChange={(e) =>
                setDraft((d) => ({
                  ...d,
                  outline_scope: e.target.value as ContextConfig["outline_scope"],
                }))
              }
            >
              <option value="near">本章附近（默认）</option>
              <option value="volume">本卷</option>
              <option value="recent">最近N章</option>
              <option value="specified">指定范围</option>
            </select>
            {draft.outline_scope === "recent" && (
              <label className="flex items-center gap-1 text-ink-3">
                最近
                <input
                  type="number"
                  min={1}
                  max={50}
                  className="w-14 rounded-md border border-line bg-paper px-1 py-0.5 text-ink"
                  value={draft.recent_n}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, recent_n: Number(e.target.value) || 1 }))
                  }
                />
                章
              </label>
            )}
            {draft.outline_scope === "specified" && (
              <label className="flex items-center gap-1 text-ink-3">
                第
                <input
                  type="number"
                  min={1}
                  className="w-14 rounded-md border border-line bg-paper px-1 py-0.5 text-ink"
                  value={draft.from_chapter}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, from_chapter: Number(e.target.value) || 1 }))
                  }
                />
                至第
                <input
                  type="number"
                  min={1}
                  className="w-14 rounded-md border border-line bg-paper px-1 py-0.5 text-ink"
                  value={draft.to_chapter}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, to_chapter: Number(e.target.value) || 1 }))
                  }
                />
                章
              </label>
            )}
          </div>

          <div className="space-y-1 border-t border-line pt-2 text-ink-3">
            <div>默认上限：{tokenBudget.default.toLocaleString()} tok</div>
            <div>
              当前模型上限：{tokenBudget.model.toLocaleString()} tok
              {ctx.token_model ? `（${ctx.token_model}）` : "（未指定模型，按默认）"}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={saving}
              className="rounded-md bg-accent px-3 py-1 text-white hover:opacity-90 disabled:opacity-40"
              onClick={() => void onSave()}
            >
              {saving ? "保存中…" : "保存"}
            </button>
            {saveMsg && <span className="text-ink-3">{saveMsg}</span>}
          </div>
        </div>
      )}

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
              {p.mode === "name_only" && (
                <span className="shrink-0 text-[11px] text-ink-3">仅名称</span>
              )}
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