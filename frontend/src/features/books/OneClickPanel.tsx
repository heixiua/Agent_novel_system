import { useEffect, useRef, useState } from "react";

import { api } from "@/api/client";
import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";
import { STYLE_PRESETS } from "./stylePresets";

type TaskInfo = {
  id: string;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  step: string;
  progress: number;
  error: string;
  result: string;
};

const STEP_LABEL: Record<string, string> = {
  queued: "排队中",
  bootstrap: "生成核心卡与角色声纹",
  world: "生成世界观、口径表与卷纲",
  plan: "生成第 1 章章纲卡",
  card: "章纲卡完成，准备写第 1 章",
  draft: "写第 1 章",
  check: "质检与机检",
  commit: "写入正文",
};

function stepLabel(step: string): string {
  return STEP_LABEL[step] || step || "处理中";
}

function resultSummary(raw: string): { words?: number; model?: string; adopted?: boolean; draft?: string } {
  try {
    const r = JSON.parse(raw || "{}");
    return {
      words: typeof r.words === "number" ? r.words : undefined,
      model: typeof r.model === "string" ? r.model : undefined,
      adopted: Boolean(r.auto_adopted),
      draft: typeof r.draft === "string" ? r.draft : undefined,
    };
  } catch {
    return {};
  }
}

export function OneClickPanel({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (bookId: string) => void;
}) {
  const [name, setName] = useState("");
  const [genre, setGenre] = useState("");
  const [style, setStyle] = useState("");
  const [premise, setPremise] = useState("");
  const [target, setTarget] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [bookId, setBookId] = useState("");
  const [task, setTask] = useState<TaskInfo | null>(null);
  const [done, setDone] = useState(false);
  const pollRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (pollRef.current !== null) window.clearInterval(pollRef.current);
    };
  }, []);

  async function pollTask(id: string) {
    try {
      const r = await api.getTask(id);
      const t = r.task as TaskInfo;
      setTask(t);
      if (t.status === "succeeded") {
        if (pollRef.current !== null) window.clearInterval(pollRef.current);
        pollRef.current = null;
        setDone(true);
        setBusy(false);
      } else if (t.status === "failed" || t.status === "cancelled") {
        if (pollRef.current !== null) window.clearInterval(pollRef.current);
        pollRef.current = null;
        setErr(t.error || "开书失败，请重试或进入书里查看已有材料");
        setBusy(false);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取任务进度失败");
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const n = name.trim();
    if (!n) {
      setErr("书名不能为空");
      return;
    }
    let tw = 0;
    const rawTarget = target.trim();
    if (rawTarget) {
      const parsed = Number(rawTarget);
      if (!Number.isFinite(parsed) || parsed < 0) {
        setErr("目标总字数必须是不小于 0 的整数（留空表示不设）");
        return;
      }
      tw = Math.floor(parsed);
    }
    setErr("");
    setBusy(true);
    setDone(false);
    setTask(null);
    try {
      const r = await api.oneClickBook(n, genre.trim(), style.trim(), premise.trim(), tw);
      setBookId(r.book.id);
      const t = { id: r.task_id, status: "pending" as const, step: "queued", progress: 0, error: "", result: "" };
      setTask(t);
      pollRef.current = window.setInterval(() => void pollTask(r.task_id), 1500);
    } catch (e) {
      setBusy(false);
      setErr(e instanceof Error ? e.message : "一键开书失败");
    }
  }

  function closePanel() {
    // 任务还在跑时关闭弹层，不能只关 UI 让它在后台继续写；
    // 用户点“取消/关闭”就是取消这次开书。
    if (busy && task?.id && !done) {
      void api.cancelTask(task.id).catch(() => {});
    }
    onClose();
  }

  const summary = task?.result ? resultSummary(task.result) : {};

  return (
    <div className="scrim z-50 flex items-center justify-center p-3" onClick={closePanel}>
      <form
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="dlg flex max-h-[92dvh] w-[min(620px,calc(100vw-24px))] flex-col overflow-hidden"
        role="dialog"
        aria-label="一键开书"
        noValidate
      >
        <EscToClose onClose={closePanel} />
        <div className="dlg-head">
          <h3 className="dlg-title">一键开书</h3>
          <span className="dlg-sub">从零到第 1 章：设定 · 章纲卡 · 正文初稿</span>
          <button type="button" className="tool-btn ml-auto" onClick={closePanel} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="dlg-body overflow-y-auto">
          <label className="field-label" htmlFor="oc-name">
            小说标题
          </label>
          <input
            id="oc-name"
            value={name}
            autoFocus
            disabled={busy || done}
            onChange={(e) => {
              setName(e.target.value);
              if (err) setErr("");
            }}
            placeholder="给作品起个名字"
            className="w-full"
          />

          <div className="mt-4 grid grid-cols-2 gap-3 max-[520px]:grid-cols-1">
            <label className="field-label" htmlFor="oc-genre">
              题材（可选）
              <input
                id="oc-genre"
                value={genre}
                disabled={busy || done}
                onChange={(e) => setGenre(e.target.value)}
                placeholder="如 历史悬疑 / 武侠"
                className="mt-1 w-full"
              />
            </label>
            <label className="field-label" htmlFor="oc-style">
              风格（可选，也可点下方模板）
              <input
                id="oc-style"
                value={style}
                disabled={busy || done}
                onChange={(e) => setStyle(e.target.value)}
                placeholder="如 冷峻 / 克制 / 黑色幽默"
                className="mt-1 w-full"
              />
            </label>
          </div>

          <div className="mt-2 flex flex-wrap gap-1.5">
            {STYLE_PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                disabled={busy || done}
                onClick={() => setStyle(p.name)}
                title={p.summary}
                className={`rounded-full border px-2.5 py-1 text-2xs transition-colors disabled:opacity-50 ${
                  style === p.name
                    ? "border-accent bg-accent/10 text-accent"
                    : "border-line bg-paper-2 text-ink-2 hover:border-ink-3"
                }`}
              >
                {p.name}
              </button>
            ))}
          </div>
          <p className="mt-1 text-2xs leading-relaxed text-ink-3">
            内置 8 套写法模板；不选则按题材走默认“番茄爽文·打脸升级流”。模板会写成 bible/风格范式.md，逐条注入正文生成。
          </p>

          <label className="field-label mt-4" htmlFor="oc-premise">
            一句话设定 / 你想要的画面
          </label>
          <textarea
            id="oc-premise"
            value={premise}
            disabled={busy || done}
            onChange={(e) => setPremise(e.target.value)}
            placeholder="例如：修真界万物头顶都有口碑金纹；见习评鉴师给第一丹阁打出一星，被少东家抬棺堵门，逼他三日内当众复评。"
            rows={3}
            className="w-full resize-y"
          />
          <p className="mt-1 text-2xs leading-relaxed text-ink-3">
            只定世界钩子 + 主角 + 核心冲突，30–80 字即可；不要把整章剧情或禁止项塞进来。这句话不会原样写进正文。
          </p>

          <label className="field-label mt-4" htmlFor="oc-target">
            目标总字数（可选）
          </label>
          <input
            id="oc-target"
            value={target}
            disabled={busy || done}
            inputMode="numeric"
            onChange={(e) => setTarget(e.target.value)}
            placeholder="如 300000（第一本建议 30 万）"
            className="w-full"
          />

          {(busy || task || done) && (
            <div className="mt-5 rounded-[7px] border border-line bg-sidebar/60 px-3 py-3">
              <div className="flex items-center justify-between gap-3">
                <span className="text-xs text-ink">
                  {done ? "开书完成" : task ? stepLabel(task.step) : "正在建书…"}
                </span>
                <span className="mono-num text-2xs text-ink-3">{task?.progress ?? 0}%</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-line/70">
                <div
                  className="h-full rounded-full bg-accent transition-[width] duration-500"
                  style={{ width: `${Math.max(3, task?.progress ?? 0)}%` }}
                />
              </div>
              {task?.status === "succeeded" && (
                <p className="mt-2 text-2xs leading-relaxed text-ink-2">
                  {summary.words ? `第 1 章 ${summary.words} 字` : "第 1 章已生成"}
                  {summary.model ? ` · ${summary.model}` : ""}
                  {summary.adopted === false ? " · 因质检 P1 未自动写入正文，草稿待复核" : " · 已写入正文"}
                </p>
              )}
              {err && <p className="mt-2 text-2xs text-danger">{err}</p>}
            </div>
          )}

          {!busy && !done && err && <p className="mt-3 text-xs text-danger" role="alert">{err}</p>}
        </div>

        <div className="dlg-foot">
          <button type="button" className="btn-quiet" onClick={closePanel}>
            {done ? "关闭" : "取消"}
          </button>
          {done ? (
            <button type="button" className="btn-primary" onClick={() => bookId && onCreated(bookId)}>
              进入第 1 章
            </button>
          ) : (
            <button type="submit" className="btn-primary" disabled={busy}>
              {busy ? "开书中…" : "开始开书"}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
