import { useEffect, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import type { Task } from "@/api/types";
import { IconRefresh } from "@/components/icons";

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
  paused: "等待确认",
  succeeded: "完成",
  failed: "失败",
  cancelled: "取消",
};

function fmtTime(s: string | null): string {
  if (!s) return "—";
  return s.replace("T", " ").slice(5, 16);
}

/**
 * 任务面板（运行记录页 + 工作台「任务」模式共用）。
 *
 * 视觉：一行一个任务条（状态点 + 类型 + 进度条 + 时间），点开看 step 链与事件。
 * 原来的 ❖ 字符当图标、裸文本当进度，现在换成点/条/等宽数字。
 */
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
    <div className="flex flex-col">
      <div className="books-bar !mt-0">
        <div className="flex items-baseline gap-2.5">
          <h2 className="books-bar-title">任务</h2>
          <span className="books-count mono-num">{tasks.length} 条</span>
        </div>
        <button onClick={() => void load()} className="btn-ghost">
          <IconRefresh size={14} />
          刷新
        </button>
      </div>

      {err && (
        <p className="mb-3 rounded-[7px] bg-[rgb(246_232_233)] px-3 py-2 text-sm text-danger" role="alert">
          {err}
        </p>
      )}

      {loading ? (
        <div aria-busy="true">
          <p className="sr-only" role="status">加载中…</p>
          <ul className="flex flex-col gap-1.5">
            {Array.from({ length: 4 }).map((_, i) => (
              <li key={i}>
                <div className="task-skeleton" aria-hidden="true">
                  <span className="skeleton-block skel-dot" />
                  <span className="skeleton-block skel-status" />
                  <span className="skeleton-block skel-kind" />
                  <span className="skeleton-block skel-step" />
                  <span className="skeleton-block skel-track" />
                  <span className="skeleton-block skel-pct" />
                  <span className="skeleton-block skel-time" />
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : tasks.length === 0 ? (
        <div className="empty-plate flex flex-col items-center px-8 py-16 text-center">
          <p className="empty-kicker">暂无任务</p>
          <p className="mt-2 font-serif text-lg text-ink">这里会记录每一次生成</p>
          <p className="mt-2 max-w-[32em] text-sm leading-relaxed text-ink-3">
            整章生成、润色、体检都会建一条任务，按构思 → 写稿 → 校验 → 提交四步留 checkpoint，
            失败可以重试，进行中可以取消。
          </p>
        </div>
      ) : (
        <ul className="task-list-stagger flex flex-col gap-1.5">
          {tasks.map((t, i) => (
            <li key={t.id} style={{ "--i": Math.min(i, 8) } as CSSProperties}>
              <button
                onClick={() => setSel(t.id)}
                className={"task-item " + (sel === t.id ? "is-on" : "")}
              >
                <span className={"task-dot status-" + t.status} aria-hidden />
                <span className="task-status">{STATUS_LABEL[t.status] ?? t.status}</span>
                <span className="task-kind">{t.kind}</span>
                <span className="task-step">{t.step || "—"}</span>
                <span className="task-bar" aria-hidden>
                  <span style={{ width: `${Math.max(2, Math.min(100, t.progress))}%` }} />
                </span>
                <span className="task-pct mono-num">{t.progress}%</span>
                <span className="task-time mono-num">{fmtTime(t.created_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {detail && (
        <section className="mt-6">
          <p className="ph-emboss mb-3">步骤进度</p>
          <ol className="step-chain">
            {STEPS.map((s, i) => {
              const st = stepState(detail.task, s);
              return (
                <li key={s} className="flex items-center gap-2">
                  <span className="step-node" data-state={st}>
                    <span className="step-mark" aria-hidden />
                    {STEP_LABEL[s]}
                  </span>
                  {i < STEPS.length - 1 && <span className="step-line" aria-hidden />}
                </li>
              );
            })}
          </ol>

          {detail.task.error && (
            <p className="mb-4 rounded-[7px] bg-[rgb(246_232_233)] px-3 py-2 text-sm leading-relaxed text-danger">
              {detail.task.error}
            </p>
          )}

          {detail.task.status === "paused" && (
            <div className="mb-4 flex items-center gap-2 rounded-[7px] bg-active/60 px-3 py-2 text-xs text-ink-2">
              <span>停在 {detail.task.step || "check"} 步，等待作者确认后继续。</span>
              <button
                onClick={async () => {
                  try {
                    await api.continueTask(detail.task.id);
                    await load();
                    const r = await api.getTask(detail.task.id);
                    setDetail(r);
                  } catch (e) {
                    setErr(e instanceof Error ? e.message : "继续任务失败");
                  }
                }}
                className="ml-auto rounded bg-accent px-2.5 py-1 text-2xs text-white hover:opacity-90"
              >
                继续
              </button>
            </div>
          )}

          <p className="ph-emboss mb-2 mt-5">事件</p>
          {detail.events.length === 0 ? (
            <p className="text-sm text-ink-3">（无）</p>
          ) : (
            <ul className="event-list">
              {detail.events.map((e, i) => (
                <li key={i}>
                  <span className="event-time mono-num">{e.at.slice(11, 19)}</span>
                  <span className="event-msg">{e.message}</span>
                </li>
              ))}
            </ul>
          )}

          <p className="ph-emboss mb-2 mt-5">checkpoint</p>
          <pre className="code-well">{JSON.stringify(detail.task.checkpoint, null, 2)}</pre>
        </section>
      )}
    </div>
  );
}
