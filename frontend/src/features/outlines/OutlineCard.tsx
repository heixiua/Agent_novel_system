import { useCallback, useEffect, useState } from "react";
import { api } from "@/api/client";
import type { CardSectionView, CardStructured, OutlineItem } from "@/api/types";
import { IconCheck, IconClose, IconPen } from "@/components/icons";

/**
 * 章纲卡（照马良截图真源的流式布局 + 字段级编辑）
 *
 * 视觉要点（对齐马良）：
 * - 无边框流式：❖ 图标 + 段标题 + 正文，不用卡片框
 * - 居中大标题 + 章节胶囊
 * - 整卡唯一滚动条
 *
 * 编辑要点（本轮新增）：
 * - **字段级**：每段独立「编辑」，只保存该段（后端精确替换，不动其它字节）
 * - 不是整篇重建（历史上整篇重建丢过 673 字节）
 * - 保存后立即读回校验 md5
 */
export function OutlineCard({
  bookId,
  item,
  onClose,
}: {
  bookId: string;
  item: OutlineItem;
  onClose: () => void;
}) {
  const [card, setCard] = useState<CardStructured | null>(null);
  const [loading, setLoading] = useState(true);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api.readCardStructured(bookId, item.rel_path);
      setCard(r);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, item.rel_path]);

  useEffect(() => {
    void load();
  }, [load]);

  function startEdit(sec: CardSectionView) {
    setEditingKey(sec.key);
    setDraft(sec.body);
    setMsg("");
    setErr("");
  }

  async function saveSection() {
    if (!editingKey) return;
    setSaving(true);
    setMsg("");
    try {
      const r = await api.patchCardFields(bookId, item.rel_path, { [editingKey]: draft });
      setMsg(`已保存「${r.changed[0] ?? editingKey}」（${r.old_chars}→${r.new_chars} 字符）`);
      setEditingKey(null);
      await load(); // 读回校验
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function ensureSections() {
    setSaving(true);
    try {
      const r = await api.patchCardFields(bookId, item.rel_path, {}, true);
      setMsg(r.added.length ? `补齐 ${r.added.length} 段` : "没有缺失的段");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "补齐失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 顶栏 */}
      <div className="flex shrink-0 items-center gap-3 border-b border-line px-6 py-2.5">
        <h2 className="text-[15px] font-medium text-ink">章纲卡</h2>
        <span className="text-xs text-ink-3">{item.name}</span>
        {card && <span className="text-2xs text-ink-3">{card.chars} 字符 · {card.sections.length} 段</span>}
        <div className="ml-auto flex items-center gap-2">
          {msg && <span className="text-xs text-accent">{msg}</span>}
          {err && <span className="text-xs text-danger">{err}</span>}
          <button
            onClick={() => void ensureSections()}
            disabled={saving}
            className="rounded px-2 py-1 text-xs text-ink-2 hover:bg-line/60 disabled:opacity-40"
            title="补齐缺失的标准段（不改已有内容）"
          >
            补齐段
          </button>
          <button onClick={onClose} className="tool-btn" aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>
      </div>

      {/* 正文区：整卡唯一滚动条 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-10 pb-16">
        {loading && <p className="pt-6 text-sm text-ink-3">加载中…</p>}
        {!loading && card && (
          <>
            <div className="flex justify-center gap-2 pt-5">
              <span className="rounded-full bg-line/60 px-3 py-1 text-2xs text-ink-2">章纲</span>
              <span className="rounded-full bg-active px-3 py-1 text-2xs text-accent">
                第 {item.name.match(/\d+/)?.[0] ?? ""} 章
              </span>
            </div>
            <h1 className="mx-auto mt-4 max-w-reading text-center text-xl font-semibold text-ink">
              {card.big_title.replace(/^章纲卡\s*·\s*/, "")}
            </h1>
            {card.intro && (
              <div className="mx-auto mt-3 max-w-reading whitespace-pre-wrap border-l-2 border-line pl-3 text-xs leading-relaxed text-ink-3">
                {card.intro}
              </div>
            )}
            <p className="my-3 text-center text-sm text-ink-3">❖</p>

            {card.sections.map((sec) => {
              const isEditing = editingKey === sec.key;
              return (
                <section key={sec.key} className="mx-auto mb-7 max-w-reading">
                  <div className="mb-2 flex items-baseline gap-2">
                    <h3 className="flex items-center gap-1.5 text-[15px] font-semibold text-ink">
                      <span className="text-xs text-ink-3">❖</span>
                      {sec.title}
                    </h3>
                    <span className="text-2xs text-ink-3">{sec.chars}字</span>
                    {!isEditing ? (
                      <button
                        onClick={() => startEdit(sec)}
                        className="ml-auto flex items-center gap-0.5 text-2xs text-ink-3 hover:text-ink"
                      >
                        <IconPen size={11} />
                        编辑
                      </button>
                    ) : (
                      <div className="ml-auto flex items-center gap-1">
                        <button
                          onClick={() => setEditingKey(null)}
                          className="rounded px-1.5 py-0.5 text-2xs text-ink-3 hover:bg-line/60"
                        >
                          取消
                        </button>
                        <button
                          onClick={() => void saveSection()}
                          disabled={saving}
                          className="flex items-center gap-0.5 rounded bg-accent px-2 py-0.5 text-2xs text-white hover:opacity-90 disabled:opacity-40"
                        >
                          <IconCheck size={11} />
                          {saving ? "保存中" : "保存本段"}
                        </button>
                      </div>
                    )}
                  </div>

                  {isEditing ? (
                    <textarea
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      spellCheck={false}
                      className="min-h-[220px] w-full resize-y rounded-md border border-line bg-sidebar px-3 py-2 font-serif text-base leading-[1.95] outline-none focus:border-accent"
                    />
                  ) : (
                    <div className="whitespace-pre-wrap font-serif text-base leading-[1.95] text-ink">
                      {sec.body || <span className="text-ink-3">（空）</span>}
                    </div>
                  )}

                  {sec.subsections.length > 0 && !isEditing && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {sec.subsections.map((s) => (
                        <span key={s} className="rounded bg-line/50 px-2 py-0.5 text-2xs text-ink-2">
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                </section>
              );
            })}

            <p className="mt-10 text-center text-2xs text-ink-3">md5 {card.md5.slice(0, 8)}</p>
          </>
        )}
      </div>
    </div>
  );
}
