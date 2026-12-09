import { useState } from "react";
import { api } from "@/api/client";
import type { Book } from "@/api/types";
import { IconClose, IconPen } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";
import { STYLE_PRESETS } from "@/features/books/stylePresets";

type Props = {
  book: Book;
  onClose: () => void;
  onSaved: (book: Book) => void;
};

/** 已有书换写法：只改 bible/风格范式.md，不碰章节、大纲、角色。 */
export function StylePanel({ book, onClose, onSaved }: Props) {
  const matched = STYLE_PRESETS.find((p) => p.name === book.style || p.id === book.style);
  const [selected, setSelected] = useState(matched?.id ?? "__custom");
  const [custom, setCustom] = useState(matched ? "" : (book.style || ""));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  async function save() {
    const preset = STYLE_PRESETS.find((p) => p.id === selected && p.id !== "__custom");
    const value = preset ? preset.name : custom.trim();
    if (!value) {
      setErr("写一个方向，或直接选一个模板。");
      return;
    }
    setSaving(true);
    setErr("");
    setMsg("");
    try {
      const r = await api.patchBook(book.id, { style: value });
      setMsg(`已写入：${value}。下一章生成时生效。`);
      onSaved(r.book);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="scrim z-[59]" onClick={onClose} />
      <div
        className="dlg fixed flex flex-col overflow-hidden"
        role="dialog"
        aria-label="写法模板"
        style={{
          left: Math.max(12, (window.innerWidth - Math.min(660, window.innerWidth - 24)) / 2),
          top: "calc(var(--topbar-h) + 12px)",
          width: "min(660px, calc(100vw - 24px))",
          height: "min(680px, calc(100dvh - var(--topbar-h) - 28px))",
          maxHeight: "calc(100dvh - var(--topbar-h) - 28px)",
          zIndex: 60,
        }}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head">
          <IconPen size={16} className="shrink-0 text-ink-3" />
          <h3 className="dlg-title">这本书怎么写</h3>
          <span className="dlg-sub">写法模板会编译成生成约束，不只是标签</span>
          <button className="tool-btn ml-auto" title="关闭" onClick={onClose}><IconClose size={15} /></button>
        </div>

        {err && <p className="px-5 pt-2 text-2xs text-danger" role="alert">{err}</p>}
        {msg && <p className="px-5 pt-2 text-2xs text-accent">{msg}</p>}

        <div className="dlg-body min-h-0 px-5 py-4">
          <p className="mb-3 text-xs leading-relaxed text-ink-3">
            当前：<span className="text-ink">{book.style || "未设"}</span>。选模板会重写
            <span className="mx-1 font-mono text-[11px]">bible/风格范式.md</span>
            ，只影响之后生成的正文；已有章节不会被改。
          </p>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {STYLE_PRESETS.map((p) => {
              const on = selected === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => { setSelected(p.id); setErr(""); setMsg(""); }}
                  className={`rounded-[8px] border px-3 py-2.5 text-left transition-colors ${
                    on ? "border-accent bg-accent/10" : "border-line bg-paper-2 hover:border-ink-3"
                  }`}
                >
                  <div className="text-xs font-medium text-ink">{p.name}</div>
                  <div className="mt-1 text-2xs leading-relaxed text-ink-3">{p.summary}</div>
                </button>
              );
            })}
          </div>

          <div className="mt-4">
            <button
              type="button"
              onClick={() => { setSelected("__custom"); setErr(""); setMsg(""); }}
              className={`text-xs ${selected === "__custom" ? "text-accent" : "text-ink-3 hover:text-ink"}`}
            >
              自定义方向（不套模板）
            </button>
            {selected === "__custom" && (
              <textarea
                value={custom}
                onChange={(e) => setCustom(e.target.value)}
                rows={3}
                placeholder="例如：冷峻、克制，靠物证推进；对话短，不解释情绪。"
                className="mt-2 w-full resize-y"
              />
            )}
          </div>

          <div className="mt-4 flex items-center gap-2">
            <button className="btn-primary" disabled={saving} onClick={() => void save()}>
              {saving ? "保存中…" : "保存写法"}
            </button>
            <span className="text-2xs text-ink-4">保存后，下一章装配会带上这套规则。</span>
          </div>
        </div>
      </div>
    </>
  );
}
