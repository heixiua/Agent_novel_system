/**
 * 备份 / 恢复弹窗（审查 P2 #11：原来是 window.prompt 手输 1/2/3）。
 *
 * 现在是可视列表：每份备份显示时间与体积，点「恢复」走行内二次确认，
 * 恢复前服务端会自动把当前内容另存一份，所以是可回退的。
 */
import { useCallback, useEffect, useState } from "react";

import { api } from "@/api/client";

type Backup = { name: string; size_mb: number; mtime: string };

type Props = {
  bookId: string;
  bookName: string;
  onClose: () => void;
  onRestored: () => void;
  onExport: (fmt: "md" | "txt") => void;
};

export function BackupPanel({ bookId, bookName, onClose, onRestored, onExport }: Props) {
  const [items, setItems] = useState<Backup[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [confirming, setConfirming] = useState("");

  const load = useCallback(async () => {
    try {
      const r = await api.listBackups(bookId);
      setItems(r.backups);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取备份列表失败");
    } finally {
      setLoading(false);
    }
  }, [bookId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function create() {
    setBusy("create");
    setMsg("正在备份…");
    try {
      const b = await api.createBackup(bookId);
      setMsg(`已备份 ${b.files} 个文件（${b.size_mb}MB）→ ${b.filename}`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "备份失败");
    } finally {
      setBusy("");
    }
  }

  async function restore(name: string) {
    setBusy(name);
    setMsg("正在恢复…");
    try {
      const r = await api.restoreBackup(bookId, name);
      setMsg(`已恢复到 ${r.restored_from}（恢复前的内容已另存）`);
      setConfirming("");
      onRestored();
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "恢复失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/20" onClick={onClose}>
      <div
        className="flex max-h-[82dvh] w-[min(620px,calc(100vw-24px))] flex-col overflow-hidden rounded-lg border border-line bg-paper shadow-xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="备份与恢复"
      >
        <div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">
          <h3 className="font-serif text-[15px] font-semibold text-ink">备份 / 恢复</h3>
          <span className="truncate text-2xs text-ink-3">《{bookName}》</span>
          <button className="ml-auto text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {loading ? (
            <p className="text-xs text-ink-3">读取中…</p>
          ) : items.length === 0 ? (
            <p className="text-xs text-ink-3">还没有备份。备份会把正文、章纲、设定一起打包。</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {items.map((b) => (
                <li key={b.name} className="rounded border border-line px-3 py-2">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-xs text-ink" title={b.name}>
                      {b.name}
                    </span>
                    <span className="ml-auto shrink-0 text-2xs text-ink-3">
                      {b.size_mb}MB · {b.mtime.replace("T", " ").slice(0, 16)}
                    </span>
                  </div>
                  {confirming === b.name ? (
                    <div className="mt-1 flex items-center gap-2">
                      <span className="text-2xs text-danger">恢复会用这份覆盖当前内容，继续？</span>
                      <button
                        disabled={busy === b.name}
                        onClick={() => void restore(b.name)}
                        className="rounded bg-danger/10 px-2 py-0.5 text-2xs text-danger hover:bg-danger/20 disabled:opacity-50"
                      >
                        确认恢复
                      </button>
                      <button onClick={() => setConfirming("")} className="text-2xs text-ink-3 hover:text-ink">
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setConfirming(b.name)}
                      className="mt-1 rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                    >
                      恢复这份
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        {(msg || err) && (
          <div className="shrink-0 px-4 pb-1">
            {msg && <p className="text-2xs text-accent">{msg}</p>}
            {err && <p className="text-2xs text-danger">{err}</p>}
          </div>
        )}

        <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-4 py-2">
          <button
            disabled={busy === "create"}
            onClick={() => void create()}
            className="rounded bg-accent px-3 py-1 text-xs text-white hover:opacity-90 disabled:opacity-50"
          >
            新建备份
          </button>
          <button onClick={() => onExport("md")} className="rounded border border-line px-3 py-1 text-xs text-ink-2 hover:bg-line/50">
            导出 Markdown
          </button>
          <button onClick={() => onExport("txt")} className="rounded border border-line px-3 py-1 text-xs text-ink-2 hover:bg-line/50">
            导出纯文本
          </button>
          <span className="ml-auto text-2xs text-ink-3">恢复前会自动另存当前内容</span>
        </div>
      </div>
    </div>
  );
}
