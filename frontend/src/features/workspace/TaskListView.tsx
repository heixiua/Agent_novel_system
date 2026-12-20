/**
 * 任务列表视图（顶栏「任务」入口）。
 *
 * 审查 P1（#3）：顶栏三个按钮只改高亮、主内容区不动，任务列表根本进不去。
 * 这里把任务真正渲染出来：按状态分组，展示 step / 进度 / 错误，可取消与重试。
 */
import { useCallback, useEffect, useState } from "react";

import { api } from "@/api/client";
import type { Task } from "@/api/types";

const STATUS_LABEL: Record<string, string> = {
  pending: "排队中",
  running: "进行中",
  paused: "等待确认",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const STATUS_COLOR: Record<string, string> = {
  pending: "text-ink-3",
  running: "text-accent",
  paused: "text-accent",
  succeeded: "text-ok",
  failed: "text-danger",
  cancelled: "text-ink-3",
};

function fmtTime(s: string | null): string {
  if (!s) return "";
  // 兼容 "2026-12-03T16:31:00" 与带时区两种
  return s.replace("T", " ").slice(5, 16);
}

export function TaskListView({ bookId }: { bookId: string }) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      const r = await api.listTasks();
      const mine = r.tasks.filter((t) => !bookId || t.book_id === bookId);
      // 进行中优先，其次按时间倒序
      mine.sort((a, b) => {
        const rank = (t: Task) =>
          t.status === "running" ? 0 : t.status === "paused" ? 1 : t.status === "pending" ? 2 : 3;
        const d = rank(a) - rank(b);
        return d !== 0 ? d : (b.created_at || "").localeCompare(a.created_at || "");
      });
      setTasks(mine);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取任务失败");
    } finally {
      setLoading(false);
    }
  }, [bookId]);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 4000);
    return () => window.clearInterval(t);
  }, [load]);

  async function act(t: Task, kind: "cancel" | "retry" | "continue") {
    setBusy(t.id);
    try {
      if (kind === "cancel") await api.cancelTask(t.id);
      else if (kind === "continue") await api.continueTask(t.id);
      else await api.retryTask(t.id);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-3 border-b border-line px-6 py-3">
        <h2 className="font-serif text-[15px] font-semibold text-ink">任务</h2>
        <span className="text-2xs text-ink-3">{tasks.length} 条</span>
        <button
          onClick={() => void load()}
          className="ml-auto rounded border border-line px-2 py-1 text-2xs text-ink-2 hover:bg-line/50"
        >
          刷新
        </button>
      </div>
      {err && <div className="px-6 py-2 text-xs text-danger">{err}</div>}
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-3">
        {loading ? (
          <p className="text-xs text-ink-3">读取中…</p>
        ) : tasks.length === 0 ? (
          <p className="text-xs text-ink-3">这本书还没有任务。生成一章后会在这里出现。</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {tasks.map((t) => (
              <li key={t.id} className="rounded border border-line px-3 py-2">
                <div className="flex items-center gap-2">
                  <span className={"text-xs font-medium " + (STATUS_COLOR[t.status] || "text-ink")}>
                    {STATUS_LABEL[t.status] || t.status}
                  </span>
                  <span className="text-xs text-ink-2">{t.kind}</span>
                  {t.step && <span className="text-2xs text-ink-3">· {t.step}</span>}
                  <span className="text-2xs text-ink-3">· {t.progress}%</span>
                  <span className="ml-auto text-2xs text-ink-3">{fmtTime(t.created_at)}</span>
                </div>
                {t.status === "running" && (
                  <div className="mt-1 h-1 w-full overflow-hidden rounded bg-line">
                    <div className="h-full bg-accent transition-all" style={{ width: `${Math.max(4, t.progress)}%` }} />
                  </div>
                )}
                {t.status === "paused" && (
                  <p className="mt-1 text-2xs text-accent">停在 {t.step || "check"} 步，等待作者确认</p>
                )}
                {t.error && <p className="mt-1 text-2xs leading-relaxed text-danger">{t.error}</p>}
                <div className="mt-1 flex gap-2">
                  {t.status === "paused" && (
                    <button
                      disabled={busy === t.id}
                      onClick={() => void act(t, "continue")}
                      className="rounded bg-accent px-2 py-0.5 text-2xs text-white hover:opacity-90 disabled:opacity-50"
                    >
                      继续
                    </button>
                  )}
                  {(t.status === "running" || t.status === "pending") && (
                    <button
                      disabled={busy === t.id}
                      onClick={() => void act(t, "cancel")}
                      className="rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
                    >
                      取消
                    </button>
                  )}
                  {(t.status === "failed" || t.status === "cancelled") && (
                    <button
                      disabled={busy === t.id}
                      onClick={() => void act(t, "retry")}
                      className="rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
                    >
                      重试
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
