/**
 * 用量面板（商业化地基的可视层）。
 *
 * 数据全部来自服务端账本，客户端不计数——所以这里显示的数字就是将来要收钱的数字。
 * 管理员额外看到每个账号的本月用量，并能直接改额度（0=不限）。
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "@/api/client";

type Summary = Awaited<ReturnType<typeof api.usageSummary>>;
type Quota = Awaited<ReturnType<typeof api.usageQuota>>;
type UserRow = Awaited<ReturnType<typeof api.usageUsers>>["users"][number];

function fmt(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

export function UsagePanel({ onClose }: { onClose: () => void }) {
  const [quota, setQuota] = useState<Quota | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [q, s] = await Promise.all([api.usageQuota(), api.usageSummary(30)]);
      setQuota(q);
      setSummary(s);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取用量失败");
    } finally {
      setLoading(false);
    }
    // 管理员才有：非管理员 403 是正常情况，不报错
    try {
      const u = await api.usageUsers();
      setUsers(u.users);
    } catch {
      setUsers(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const days = useMemo(() => {
    if (!summary) return [];
    const entries = Object.entries(summary.by_day).slice(-14);
    const max = Math.max(1, ...entries.map(([, v]) => v.prompt_tokens + v.completion_tokens));
    return entries.map(([d, v]) => ({ day: d, n: v.prompt_tokens + v.completion_tokens, ratio: (v.prompt_tokens + v.completion_tokens) / max }));
  }, [summary]);

  const models = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.by_model)
      .map(([m, v]) => ({ model: m, calls: v.calls, tokens: v.prompt_tokens + v.completion_tokens }))
      .sort((a, b) => b.tokens - a.tokens);
  }, [summary]);

  async function saveQuota(uid: string) {
    const raw = (draft[uid] ?? "").trim();
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) {
      setErr("额度要填 0 或正整数（0=不限）");
      return;
    }
    setBusy(uid);
    setMsg("");
    try {
      await api.setUserQuota(uid, Math.floor(n));
      setMsg("额度已保存，对该账号下一次调用立即生效");
      setUsers((prev) => prev?.map((u) => (u.id === uid ? { ...u, quota_tokens: Math.floor(n) } : u)) ?? prev);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setBusy("");
    }
  }

  const pct = quota && quota.limit_tokens ? Math.min(100, (quota.used_tokens / quota.limit_tokens) * 100) : 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/10" onClick={onClose}>
      <div
        className="flex max-h-[82dvh] w-[min(680px,calc(100vw-24px))] flex-col overflow-hidden rounded-lg border border-line bg-paper shadow-xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="用量统计"
      >
        <div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">
          <h3 className="font-serif text-[15px] font-semibold text-ink">用量统计</h3>
          <span className="text-2xs text-ink-3">服务端账本 · 近 30 天</span>
          <button className="ml-auto text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {loading ? (
            <p className="text-xs text-ink-3">读取中…</p>
          ) : (
            <>
              {/* 本月额度 */}
              <div className="rounded border border-line px-3 py-2">
                <div className="flex items-baseline gap-2">
                  <span className="text-xs text-ink-2">本月已用</span>
                  <span className="text-2xs text-ink-3">自然月</span>
                  <span className="font-mono text-lg text-ink">{fmt(quota?.used_tokens ?? 0)}</span>
                  <span className="text-2xs text-ink-3">
                    {quota?.limit_tokens ? `/ ${fmt(quota.limit_tokens)} tokens` : "tokens（未设额度，不限制）"}
                  </span>
                  {quota?.exceeded && <span className="ml-auto text-2xs text-danger">已超额</span>}
                </div>
                {!!quota?.limit_tokens && (
                  <div className="mt-2 h-1 w-full overflow-hidden rounded bg-line">
                    <div className="h-full bg-accent" style={{ width: `${pct}%` }} />
                  </div>
                )}
                <p className="mt-1 text-2xs text-ink-3">
                  额度每月 1 日重置。调用由服务端转发并计数，客户端改不了这个数字。
                </p>
              </div>

              {/* 总量 */}
              <h4 className="mt-3 mb-1 text-xs font-medium text-ink-2">近 30 天</h4>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { label: "调用次数", v: summary?.total.calls ?? 0 },
                  { label: "总 tokens", v: summary?.total.total_tokens ?? 0 },
                  { label: "降级次数", v: summary?.total.degraded ?? 0 },
                ].map((c) => (
                  <div key={c.label} className="rounded border border-line px-3 py-2">
                    <p className="text-2xs text-ink-3">{c.label}</p>
                    <p className="font-mono text-base text-ink">{fmt(c.v)}</p>
                  </div>
                ))}
              </div>

              {/* 按天 */}
              <h4 className="mt-4 mb-1 text-xs font-medium text-ink-2">每日用量</h4>
              {days.length === 0 ? (
                <p className="text-2xs text-ink-3">还没有调用记录。</p>
              ) : (
                <div className="flex h-16 items-end gap-1">
                  {days.map((d) => (
                    <div key={d.day} className="group relative flex-1" title={`${d.day} · ${d.n} tokens`}>
                      <div
                        className="w-full rounded-sm bg-accent/70 group-hover:bg-accent"
                        style={{ height: `${Math.max(3, d.ratio * 56)}px` }}
                      />
                    </div>
                  ))}
                </div>
              )}

              {/* 按模型 */}
              <h4 className="mt-4 mb-1 text-xs font-medium text-ink-2">按模型</h4>
              {models.length === 0 ? (
                <p className="text-2xs text-ink-3">还没有调用记录。</p>
              ) : (
                <table className="w-full text-2xs">
                  <thead>
                    <tr className="text-left text-ink-3">
                      <th className="py-1 font-normal">模型</th>
                      <th className="py-1 text-right font-normal">调用</th>
                      <th className="py-1 text-right font-normal">tokens</th>
                    </tr>
                  </thead>
                  <tbody>
                    {models.map((m) => (
                      <tr key={m.model} className="border-t border-line/60">
                        <td className="truncate py-1 text-ink" title={m.model}>
                          {m.model}
                        </td>
                        <td className="py-1 text-right font-mono text-ink-2">{m.calls}</td>
                        <td className="py-1 text-right font-mono text-ink-2">{fmt(m.tokens)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {/* 管理员：账号额度 */}
              {users && (
                <>
                  <h4 className="mt-5 mb-1 text-xs font-medium text-ink-2">账号额度（管理员）</h4>
                  <p className="mb-2 text-2xs text-ink-3">
                    0 = 不限。填数字后点保存，对该账号下一次调用立即生效。
                  </p>
                  <ul className="flex flex-col gap-1">
                    {users.map((u) => (
                      <li key={u.id} className="flex flex-wrap items-center gap-2 rounded border border-line px-2 py-1.5">
                        <span className="text-xs text-ink">
                          {u.display_name || u.username}
                          {u.is_admin && <span className="ml-1 text-2xs text-ink-3">管理员</span>}
                        </span>
                        <span className="text-2xs text-ink-3">本月 {fmt(u.used_tokens)}</span>
                        <input
                          value={draft[u.id] ?? String(u.quota_tokens)}
                          onChange={(e) => setDraft((p) => ({ ...p, [u.id]: e.target.value }))}
                          inputMode="numeric"
                          className="ml-auto w-24 rounded border border-line bg-sidebar px-2 py-0.5 text-right font-mono text-2xs text-ink outline-none focus:border-accent"
                          aria-label={`${u.username} 的月度额度`}
                        />
                        <button
                          disabled={busy === u.id}
                          onClick={() => void saveQuota(u.id)}
                          className="rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
                        >
                          保存
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </div>

        {(msg || err) && (
          <div className="shrink-0 px-4 pb-2">
            {msg && <p className="text-2xs text-accent">{msg}</p>}
            {err && <p className="text-2xs text-danger">{err}</p>}
          </div>
        )}
      </div>
    </div>
  );
}
