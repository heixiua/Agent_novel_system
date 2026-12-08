/**
 * 应用内确认 / 输入弹窗。
 *
 * 为什么不用 window.confirm / prompt：
 * WebView2 原生弹窗的标题栏会显示 `127.0.0.1:端口 显示`，用户明确要求不要出现。
 * 这里用 Promise + 全局 Host 替代，交互和视觉与应用内其他弹窗一致。
 */
import { useEffect, useRef, useState } from "react";

export type ConfirmOptions = {
  title?: string;
  confirmText?: string;
  cancelText?: string;
  tone?: "default" | "danger";
};

export type PromptOptions = {
  title?: string;
  confirmText?: string;
  cancelText?: string;
  placeholder?: string;
};

type ConfirmRequest = {
  kind: "confirm";
  message: string;
  opts: ConfirmOptions;
  resolve: (v: boolean) => void;
};

type PromptRequest = {
  kind: "prompt";
  message: string;
  defaultValue: string;
  opts: PromptOptions;
  resolve: (v: string | null) => void;
};

type Request = ConfirmRequest | PromptRequest;

let pushRequest: ((r: Request) => void) | null = null;
const pendingRequests: Request[] = [];

function enqueue(r: Request) {
  if (pushRequest) pushRequest(r);
  else pendingRequests.push(r);
}

export function appConfirm(message: string, opts: ConfirmOptions = {}) {
  return new Promise<boolean>((resolve) => {
    enqueue({ kind: "confirm", message, opts, resolve });
  });
}

export function appPrompt(message: string, defaultValue = "", opts: PromptOptions = {}) {
  return new Promise<string | null>((resolve) => {
    enqueue({ kind: "prompt", message, defaultValue, opts, resolve });
  });
}

export function AppDialogHost() {
  const [queue, setQueue] = useState<Request[]>([]);
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const current = queue[0] ?? null;

  useEffect(() => {
    pushRequest = (r) => setQueue((q) => [...q, r]);
    if (pendingRequests.length) {
      const flushing = pendingRequests.splice(0);
      setQueue((q) => [...q, ...flushing]);
    }
    return () => {
      pushRequest = null;
    };
  }, []);

  useEffect(() => {
    if (!current) return;
    setDraft(current.kind === "prompt" ? current.defaultValue : "");
    const t = window.setTimeout(() => inputRef.current?.focus(), 30);
    return () => window.clearTimeout(t);
  }, [current]);

  if (!current) return null;

  const title = current.opts.title || (current.kind === "confirm" ? "请确认" : "请输入");
  const confirmText = current.opts.confirmText || "确定";
  const cancelText = current.opts.cancelText || "取消";

  function finish(result: boolean | string | null) {
    if (!current) return;
    if (current.kind === "confirm") current.resolve(Boolean(result));
    else current.resolve(typeof result === "string" ? result : null);
    setQueue((q) => q.slice(1));
  }

  return (
    <div
      className="fixed inset-0 z-[95] flex items-center justify-center bg-ink/15 px-4"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) finish(current.kind === "confirm" ? false : null);
      }}
    >
      <div
        className="w-[460px] max-w-[94vw] overflow-hidden rounded-lg border border-line bg-paper shadow-xl"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            finish(current.kind === "confirm" ? false : null);
          }
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            finish(current.kind === "confirm" ? true : draft);
          }
        }}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <div className="text-sm font-medium text-ink">{title}</div>
          <button
            className="text-lg leading-none text-ink-3 hover:text-ink"
            onClick={() => finish(current.kind === "confirm" ? false : null)}
            aria-label="关闭"
          >
            ×
          </button>
        </div>

        <div className="max-h-[65vh] overflow-y-auto px-5 py-4">
          <div className="whitespace-pre-wrap text-sm leading-7 text-ink-2">{current.message}</div>
          {current.kind === "prompt" && (
            <input
              ref={inputRef}
              className="mt-3 w-full rounded-md border border-line bg-white px-3 py-2 text-sm text-ink outline-none focus:border-accent"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={current.opts.placeholder || ""}
            />
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-line px-5 py-3">
          <button
            className="rounded-md border border-line px-3 py-1.5 text-xs text-ink-2 hover:bg-black/[0.03]"
            onClick={() => finish(current.kind === "confirm" ? false : null)}
          >
            {cancelText}
          </button>
          <button
            className={
              current.kind === "confirm" && current.opts.tone === "danger"
                ? "rounded-md bg-[#8c3a32] px-3 py-1.5 text-xs text-white hover:bg-[#7a312a]"
                : "rounded-md bg-accent px-3 py-1.5 text-xs text-white hover:opacity-90"
            }
            onClick={() => finish(current.kind === "confirm" ? true : draft)}
          >
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  );
}
