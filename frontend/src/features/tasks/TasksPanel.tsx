import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { Task } from "@/api/types";

/** 任务步骤顺序（对齐 ainovel-cli 的 step 级 checkpoint） */
const STEPS = ["plan", "draft", "check", "commit"];
const STEP_LABEL: Record<string, string> = {
  plan: "构思",
  draft: "写稿",
  check: "校验",
  commit: "提交",
};

const STATUS_LABEL: Record<string, string> = {
  pending: "排队",
  running: "运行中",
  succeeded: "完成",
  failed: "失败",
  cancelled: "取消",
};

/** 任务面板：列表 + 选中任务的 step 进度与事件流 */
export function TasksPanel() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [detail, setDetail] = useState<{ task: Task; events: { at: string; level: string; message: string }[] } | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  async function load() {
    setLoading(true);
    try {
      const r = await api.listTasks();
      setTasks(r.tasks);
      setErr("");
      if (!sel && r.tasks.length) setSel(r.tasks[0].id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!sel) {
      setDetail(null);
      return;
    }
    let alive = true;
    (async () => {
      try {
        const r = await api.getTask(sel);
        if (alive) setDetail(r);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "详情加载失败");
      }
    })();
    return () => {
      alive = false;
    };
  }, [sel]);

  function stepState(t: Task, step: string): "done" | "current" | "todo" {
    const cur = STEPS.indexOf(t.step);
    const idx = STEPS.indexOf(step);
    if (t.status === "succeeded") return "done";
    if (cur < 0) return "todo";
    if (idx < cur) return "done";
    if (idx === cur) return "current";
    return "todo";
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex shrink-0 items-center gap-3 px-6 py-3">
        <h2 className="font-serif text-lg font-semibold">任务</h2>
        <span className="text-xs text-ink-3">{tasks.length} 条</span>
        <button onClick={() => void load()} className="ml-auto text-sm text-ink-3 hover:text-ink">
          刷新
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-10">
        {err && <p className="mb-3 text-sm text-danger">{err}</p>}
        {loading && <p className="text-sm text-ink-3">加载中…</p>}
        {!loading && tasks.length === 0 && (
          <p className="text-sm text-ink-3">还没有任务。生成草稿时会自动建任务。</p>
        )}

        <ul className="mb-6">
          {tasks.map((t) => (
            <li key={t.id}>
              <button
                onClick={() => setSel(t.id)}
                className={
                  "flex w-full items-baseline gap-3 rounded-md px-3 py-2 text-left text-sm transition-colors " +
                  (sel === t.id ? "bg-active font-semibold text-ink" : "text-ink-2 hover:bg-line/60")
                }
              >
                <span className="text-xs text-ink-3">{STATUS_LABEL[t.status] ?? t.status}</span>
                <span className="flex-1 truncate">{t.kind}</span>
                <span className="text-xs text-ink-3">{t.progress}%</span>
              </button>
            </li>
          ))}
        </ul>

        {detail && (
          <section>
            <h3 className="mb-3 flex items-center gap-2 font-serif text-base font-semibold text-ink">
              <span className="text-xs text-ink-3">❖</span>步骤进度
            </h3>
            {/* step 级 checkpoint 可视化 */}
            <ol className="mb-6 flex items-center gap-2">
              {STEPS.map((s, i) => {
                const st = stepState(detail.task, s);
                return (
                  <li key={s} className="flex items-center gap-2">
                    <span
                      className={
                        "rounded-full px-3 py-1 text-xs " +
                        (st === "done"
                          ? "bg-active text-accent"
                          : st === "current"
                            ? "bg-ink text-white"
                            : "bg-line/60 text-ink-3")
                      }
                    >
                      {STEP_LABEL[s]}
                    </span>
                    {i < STEPS.length - 1 && <span className="text-xs text-ink-3">→</span>}
                  </li>
                );
              })}
            </ol>

            {detail.task.error && (
              <p className="mb-4 rounded-md bg-line/60 px-3 py-2 text-sm text-danger">{detail.task.error}</p>
            )}

            <h3 className="mb-2 flex items-center gap-2 font-serif text-base font-semibold text-ink">
              <span className="text-xs text-ink-3">❖</span>事件
            </h3>
            <ul className="space-y-1">
              {detail.events.length === 0 && <li className="text-sm text-ink-3">（无）</li>}
              {detail.events.map((e, i) => (
                <li key={i} className="text-sm text-ink-2">
                  <span className="mr-2 text-xs text-ink-3">{e.at.slice(11, 19)}</span>
                  {e.message}
                </li>
              ))}
            </ul>

            <h3 className="mb-2 mt-6 flex items-center gap-2 font-serif text-base font-semibold text-ink">
              <span className="text-xs text-ink-3">❖</span>checkpoint
            </h3>
            <pre className="overflow-x-auto whitespace-pre-wrap text-xs text-ink-2">
              {JSON.stringify(detail.task.checkpoint, null, 2)}
            </pre>
          </section>
        )}
      </div>
    </div>
  );
}
