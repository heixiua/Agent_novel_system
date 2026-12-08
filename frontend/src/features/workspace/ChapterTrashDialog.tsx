import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { appConfirm } from "@/features/ui/appDialogs";
import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose, IconTrash } from "@/components/icons";

/**
 * 章节回收站（P2-13）。
 *
 * 删除章节时后端把正文移进 `chapters/_trash/` 并写 sidecar 元数据（标题/章号/时间），
 * 这里列出全部可恢复章节，一键还原正文+标题+章号。
 * 只读真实磁盘文件，不编造"可恢复"。
 */
type TrashItem = {
  file: string;
  number: number;
  title: string;
  bytes: number;
  deleted_at: string;
  in_subdir: boolean;
};

export function ChapterTrashDialog({
  bookId,
  onClose,
  onRestored,
}: {
  bookId: string;
  onClose: () => void;
  onRestored: (n: number) => void;
}) {
  const [items, setItems] = useState<TrashItem[] | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");

  async function load() {
    setErr("");
    try {
      const r = await api.chapterTrash(bookId);
      setItems(r.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取章节回收站失败");
      setItems([]);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookId]);

  async function restore(it: TrashItem) {
    if (!(await appConfirm(`恢复「第 ${it.number} 章 ${it.title || ""}」？\n正文会写回 chapters/第${it.number}章.md。`, {
      title: "恢复章节",
      confirmText: "恢复",
    }))) return;
    setBusy(it.file);
    setErr("");
    setMsg("");
    try {
      const r = await api.restoreChapterTrash(bookId, it.file);
      setMsg(`已恢复第 ${r.chapter.number} 章「${r.chapter.title || it.title}」（${r.chapter.word_count} 字）`);
      await load();
      onRestored(r.chapter.number);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "恢复失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="scrim z-[70] flex items-center justify-center p-3" onClick={onClose} role="dialog" aria-label="章节回收站">
      <EscToClose onClose={onClose} />
      <div
        className="dlg w-[min(620px,calc(100vw-24px))] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="dlg-head">
          <IconTrash size={15} className="shrink-0 text-ink-3" />
          <h3 className="dlg-title">章节回收站</h3>
          <span className="dlg-sub">删掉的章节在这里，可一键恢复</span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="dlg-body !max-h-[62vh]">
          {err && <p className="mb-2 text-xs text-danger" role="alert">{err}</p>}
          {msg && <p className="mb-2 text-xs text-accent" role="status">{msg}</p>}
          {items === null && <p className="text-xs text-ink-3">读取中…</p>}
          {items && items.length === 0 && (
            <p className="text-xs leading-relaxed text-ink-2">
              回收站是空的。删除章节后会出现在这里，不会直接消失。
            </p>
          )}
          {items && items.length > 0 && (
            <table className="w-full text-xs">
              <thead className="text-2xs text-ink-3">
                <tr>
                  <th className="py-1 text-left font-normal">章号</th>
                  <th className="text-left font-normal">标题</th>
                  <th className="text-right font-normal">字数</th>
                  <th className="text-left font-normal">删除时间</th>
                  <th className="text-right font-normal">操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.file} className="border-t border-line/70">
                    <td className="py-1.5 text-ink-2">第 {it.number} 章</td>
                    <td className="max-w-[180px] truncate text-ink" title={it.title}>
                      {it.title || "（无标题）"}
                    </td>
                    <td className="text-right mono-num text-ink-2">{Math.round(it.bytes / 3)}</td>
                    <td className="text-2xs text-ink-3">{(it.deleted_at || "").replace("T", " ").slice(0, 19)}</td>
                    <td className="text-right">
                      <button
                        onClick={() => void restore(it)}
                        disabled={!!busy}
                        className="btn-quiet h-7 px-2 text-2xs"
                      >
                        {busy === it.file ? "恢复中…" : "恢复"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="pt-2 text-2xs leading-relaxed text-ink-3">
            文件在书的 <code className="text-ink-2">chapters/_trash/</code> 下，正文不删；恢复会保留删除前的标题与章号。
            若该章号已被占用，会明确提示而不是覆盖。
          </p>
        </div>
      </div>
    </div>
  );
}
