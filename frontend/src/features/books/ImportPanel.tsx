/**
 * 导入旧稿弹窗：选文件 → 预览拆章 → 确认导入。
 *
 * 关键设计：先 dry_run 让用户看见"拆成几章、每章标题和开头"，
 * 拆错了可以换切法再来，而不是一头扎进去生成 200 个错章节。
 */
import { useRef, useState } from "react";

import { api } from "@/api/client";

import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";
type Preview = {
  mode: "heading" | "length";
  note: string;
  count: number;
  total_chars: number;
  chapters: { number: number; title: string; chars: number; head: string }[];
};

/** 小文件别显示成 0KB（审查 P3）。 */
function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function ImportPanel({ onClose, onImported }: { onClose: () => void; onImported: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [mode, setMode] = useState<"auto" | "heading" | "length">("auto");
  const [target, setTarget] = useState(2500);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  function form(dry: boolean) {
    const fd = new FormData();
    if (file) fd.append("file", file);
    fd.append("name", name);
    fd.append("genre", "");
    fd.append("mode", mode);
    fd.append("target_chars", String(target));
    fd.append("dry_run", dry ? "true" : "false");
    return fd;
  }

  async function doPreview() {
    if (!file) {
      setErr("先选一个 txt / md 文件");
      return;
    }
    const ext = (file.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
    if (![".txt", ".md", ".markdown", ".text"].includes(ext)) {
      setErr(`只能导入 txt / md 纯文本（当前是 ${ext || "无扩展名"}）。Word 文档请先另存为 txt。`);
      return;
    }
    setBusy("preview");
    setErr("");
    setMsg("");
    try {
      const r = await api.importBook(form(true));
      if (r.dry_run && r.chapters) {
        setPreview({
          mode: r.mode,
          note: r.note,
          count: r.count ?? r.chapters.length,
          total_chars: r.total_chars ?? 0,
          chapters: r.chapters,
        });
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "预览失败");
      setPreview(null);
    } finally {
      setBusy("");
    }
  }

  async function doImport() {
    if (!file) return;
    setBusy("import");
    setErr("");
    try {
      const r = await api.importBook(form(false));
      setMsg(`已导入 ${r.chapters ?? 0} 章`);
      onImported();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "导入失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="scrim z-50 flex items-center justify-center p-3" onClick={onClose}>
      <div
        className="flex max-h-[84dvh] w-[min(660px,calc(100vw-24px))] flex-col overflow-hidden dlg"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="导入旧稿"
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head">
          <h3 className="dlg-title">导入旧稿</h3>
          <span className="dlg-sub">txt / md，自动拆章</span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="dlg-body">
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => inputRef.current?.click()}
              className="rounded border border-line px-3 py-1 text-xs text-ink-2 hover:bg-line/50"
            >
              选择文件
            </button>
            <span className="dlg-sub truncate">
              {file ? `${file.name} · ${fmtSize(file.size)}` : "还没有选文件"}
            </span>
            <input
              ref={inputRef}
              type="file"
              accept=".txt,.md,text/plain,text/markdown"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setFile(f);
                setPreview(null);
                setErr("");
                setMsg("");
                // accept 只是对话框过滤，用户能切「所有文件」选到 .docx；这里再挡一次
                if (f) {
                  const ext = (f.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
                  if (![".txt", ".md", ".markdown", ".text"].includes(ext)) {
                    setFile(null);
                    setErr(`「${f.name}」不是 txt / md。Word 文档请先另存为纯文本再导入。`);
                    e.target.value = "";
                  }
                }
              }}
            />
          </div>

          <label className="mt-3 block text-xs text-ink-2">
            书名（留空用文件名）
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：长夜将尽"
              className="mt-1 w-full rounded border border-line bg-sidebar px-2 py-1 text-xs text-ink outline-none focus:border-accent"
            />
          </label>

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <label className="text-xs text-ink-2">
              切法
              <select
                value={mode}
                onChange={(e) => {
                  setMode(e.target.value as "auto" | "heading" | "length");
                  setPreview(null);
                }}
                className="ml-1 rounded border border-line bg-sidebar px-2 py-1 text-xs text-ink outline-none focus:border-accent"
              >
                <option value="auto">自动（先按标题）</option>
                <option value="heading">只按章节标题</option>
                <option value="length">按长度切</option>
              </select>
            </label>
            {mode !== "heading" && (
              <label className="text-xs text-ink-2">
                每章约
                <input
                  type="number"
                  min={500}
                  max={20000}
                  step={500}
                  value={target}
                  onChange={(e) => setTarget(Number(e.target.value) || 2500)}
                  className="mx-1 w-20 rounded border border-line bg-sidebar px-2 py-1 text-right font-mono text-xs text-ink outline-none focus:border-accent"
                />
                字
              </label>
            )}
            <button
              disabled={busy === "preview" || !file}
              onClick={() => void doPreview()}
              className="ml-auto rounded border border-line px-3 py-1 text-xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
            >
              {busy === "preview" ? "解析中…" : "预览拆章"}
            </button>
          </div>

          {preview && (
            <div className="mt-3 rounded border border-line px-3 py-2">
              <p className="text-xs text-ink">
                将拆成 <span className="font-mono">{preview.count}</span> 章，共{" "}
                <span className="font-mono">{preview.total_chars.toLocaleString()}</span> 字
                <span className="dlg-sub ml-2">{preview.note}</span>
              </p>
              <ul className="mt-2 max-h-56 overflow-y-auto">
                {preview.chapters.map((c) => (
                  <li key={c.number} className="flex items-baseline gap-2 border-t border-line/60 py-1">
                    <span className="w-10 shrink-0 text-2xs text-ink-3">#{c.number}</span>
                    <span className="truncate text-xs text-ink" title={c.title}>
                      {c.title}
                    </span>
                    <span className="ml-auto shrink-0 font-mono text-2xs text-ink-3">{c.chars}字</span>
                  </li>
                ))}
              </ul>
              {preview.count > preview.chapters.length && (
                <p className="mt-1 text-2xs text-ink-3">只显示前 {preview.chapters.length} 章</p>
              )}
            </div>
          )}
        </div>

        {(msg || err) && (
          <div className="shrink-0 px-4 pb-1">
            {msg && <p className="text-2xs text-accent">{msg}</p>}
            {err && <p className="text-2xs text-danger">{err}</p>}
          </div>
        )}

        <div className="flex shrink-0 items-center gap-2 border-t border-line px-4 py-2">
          <span className="dlg-sub">导入只写新书，不会动已有内容</span>
          <button
            disabled={busy === "import" || !preview}
            onClick={() => void doImport()}
            className="ml-auto rounded bg-accent px-3 py-1 text-xs text-white hover:opacity-90 disabled:opacity-50"
          >
            {busy === "import" ? "导入中…" : "确认导入"}
          </button>
        </div>
      </div>
    </div>
  );
}
