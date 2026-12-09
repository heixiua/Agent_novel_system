import { useEffect, useMemo, useState } from "react";
import { api } from "@/api/client";
import type {
  OutlineBoard as BoardData,
  OutlineBoardCard,
  OutlineBoardVolume,
  OutlineItem,
} from "@/api/types";
import {
  IconChevronDown,
  IconClose,
  IconDoc,
  IconInfo,
  IconMore,
  IconPen,
  IconPlus,
} from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";

/**
 * 章纲 tab · 卡片式（权威规格第六节，唯一还标 ⬜ 的大块）
 *
 * 结构：全局大纲卡 → 顶部工具行（已加载 N / 倒序）→ 卷卡 ×N
 *       → 章纲条目（序号 章名 / 摘要 / 标签胶囊 / 伏笔清单）→ 添加草纲
 *
 * 视觉：无边框流式分组，靠间距 / 淡底 / 字重分层，不嵌套带边框卡片 + 阴影。
 * 数据：主源 api.getOutlineBoard(bookId)；未落地/失败时降级 api.listOutlines 兜底。
 */

/** API 契约（保留 listOutlines 降级路径，保证主源异常时卡片板仍可见） */
type BoardApi = {
  getOutlineBoard?: (bookId: string) => Promise<BoardData>;
  listOutlines: (
    bookId: string,
    kind?: string,
  ) => Promise<{ ok: boolean; items: OutlineItem[] }>;
};

/** 降级：把 listOutlines 的扁平条目折成「一个卷 + N 章纲卡」，保证 UI 可见可点 */
/** 卷纲原文是 Markdown；侧栏只做只读预览，去掉 # 记号并按标题/条目分层。 */
function VolumeOutlineBody({ text }: { text: string }) {
  const normalized = text.replace(/\s+(#{1,6})\s+/g, "\n$1 ").trim();
  return (
    <div className="mt-1 rounded-md bg-input px-2.5 py-2 text-xs leading-relaxed text-ink-2">
      {normalized.split(/\r?\n/).map((raw, i) => {
        const line = raw.trim();
        if (!line) return null;
        const heading = line.match(/^(#{1,6})\s+(.+)$/);
        if (heading) {
          return (
            <div
              key={i}
              className={
                heading[1].length <= 2
                  ? "mt-2 font-semibold text-ink first:mt-0"
                  : "mt-1.5 font-medium text-ink-2"
              }
            >
              {heading[2]}
            </div>
          );
        }
        const bullet = line.match(/^[-*•]\s+(.+)$/);
        if (bullet) {
          return (
            <div key={i} className="pl-2.5">
              · {bullet[1]}
            </div>
          );
        }
        return (
          <p key={i} className="mt-0.5">
            {line}
          </p>
        );
      })}
    </div>
  );
}

function fallbackBoard(items: OutlineItem[]): BoardData {
  const cards: OutlineBoardCard[] = items
    .filter((it) => it.kind === "card" || it.kind === "detail")
    .map((it, i) => ({
      no: i + 1,
      title: it.name.replace(/\.md$/, ""),
      summary: "",
      tags: [],
      foreshadow_count: 0,
      rel_path: it.rel_path,
    }));
  const volumeItems = items.filter((it) => it.kind === "volume" || it.kind === "arc");
  const volumes: OutlineBoardVolume[] = volumeItems.length
    ? volumeItems.map((v, i) => ({
        volume_no: i + 1,
        name: v.name.replace(/\.md$/, ""),
        summary: "",
        meta: { chapters: 0, target_words: 0, target_chapters: 0, cards: cards.length },
        expand_content: "",
        cards,
      }))
    : cards.length || items.length
      ? [
          {
            volume_no: 1,
            name: "第一卷",
            summary: "",
            meta: { chapters: 0, target_words: 0, target_chapters: 0, cards: cards.length },
            expand_content: "",
            cards,
          },
        ]
      : [];
  return {
    ok: true,
    global_card: { title: "全局大纲", summary: "", empty: true },
    volumes,
    loaded_count: cards.length,
    total: String(cards.length),
  };
}

export function OutlineBoard({
  bookId,
  onOpenCard,
}: {
  bookId: string;
  /** 点击章纲条目 → WorkspacePage 打开现有 OutlineCard 详情 */
  onOpenCard: (item: OutlineItem) => void;
}) {
  const [board, setBoard] = useState<BoardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [reverse, setReverse] = useState(false);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [notice, setNotice] = useState("");
  // 旧稿实测：章纲 tab 有「搜索章纲」框 + 「章纲工具说明」帮助按钮
  const [q, setQ] = useState("");
  // 「添加草纲」：真建卡（此前只弹提示，主路径不可用）
  const [reloadKey, setReloadKey] = useState(0);
  const [addOpen, setAddOpen] = useState(false);
  const [addVol, setAddVol] = useState(0);
  const [addNo, setAddNo] = useState(1);
  const [addTitle, setAddTitle] = useState("");
  const [addBusy, setAddBusy] = useState(false);
  const [addErr, setAddErr] = useState("");
  // 卷纲编辑：直接读写 outlines/01_大纲与规划/卷纲_第N卷.md，不再只读预览
  const [volEdit, setVolEdit] = useState<OutlineBoardVolume | null>(null);
  const [volText, setVolText] = useState("");
  const [volLoading, setVolLoading] = useState(false);
  const [volSaving, setVolSaving] = useState(false);
  const [volErr, setVolErr] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      setErr("");
      const client = api as unknown as BoardApi;
      try {
        if (client.getOutlineBoard) {
          const r = await client.getOutlineBoard(bookId);
          if (!alive) return;
          setBoard(r);
          return;
        }
        // 降级：API 尚未落地时用已有 listOutlines
        const r = await client.listOutlines(bookId);
        if (!alive) return;
        setBoard(fallbackBoard(r.items ?? []));
      } catch (e) {
        if (!alive) return;
        // 主源失败也尝试降级，保证卡片板始终可见
        try {
          const r = await client.listOutlines(bookId);
          if (!alive) return;
          setBoard(fallbackBoard(r.items ?? []));
          setErr("");
        } catch {
          setErr(e instanceof Error ? e.message : "加载失败");
        }
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, reloadKey]);

  const volumes = useMemo(() => {
    const v = board?.volumes ?? [];
    return reverse ? [...v].reverse() : v;
  }, [board, reverse]);

  /** 打开「添加草纲」：默认章号取全板最大章号 + 1 */
  function openAdd(vol: number) {
    const nums = (board?.volumes ?? []).flatMap((v) => (v.cards ?? []).map((c) => c.no));
    setAddVol(vol);
    setAddNo((nums.length ? Math.max(...nums) : 0) + 1);
    setAddTitle("");
    setAddErr("");
    setAddOpen(true);
  }

  /** 真建章纲卡：写 outlines/02_章纲卡/第NN章.md，成功后刷新卡片板 */
  async function createCard() {
    const no = Number(addNo);
    const title = addTitle.trim();
    if (!Number.isInteger(no) || no < 1 || no > 9999) {
      setAddErr("章号需为 1–9999 的整数");
      return;
    }
    if (!title) {
      setAddErr("请填写章名");
      return;
    }
    if ((board?.volumes ?? []).some((v) => (v.cards ?? []).some((c) => c.no === no))) {
      setAddErr(`第${no}章已有章纲卡，请换一个章号`);
      return;
    }
    setAddBusy(true);
    setAddErr("");
    try {
      const nn = String(no).padStart(2, "0");
      const rel = `02_章纲卡/第${nn}章.md`;
      const text = [
        `# 章纲卡 · 第${nn}章《${title}》`,
        "",
        "## 章节作用",
        "（待补充）",
        "",
        "## 章节梗概",
        "（待补充）",
        "",
        "## 硬规则",
        "（待补充）",
        "",
        "## 场景拍",
        "（待补充）",
        "",
        "## 伏笔",
        "（待补充）",
        "",
        "## 元数据",
        "悬念：中",
        "转折：低",
        "",
      ].join("\n");
      await api.createOutline(bookId, rel, text);
      setAddOpen(false);
      setNotice(`已添加第${nn}章《${title}》章纲卡`);
      setReloadKey((k) => k + 1);
    } catch (e) {
      setAddErr(e instanceof Error ? e.message : "创建失败");
    } finally {
      setAddBusy(false);
    }
  }

  function toggleExpand(no: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(no)) next.delete(no);
      else next.add(no);
      return next;
    });
  }

  async function openVolumeEditor(v: OutlineBoardVolume) {
    if (!v.rel_path) {
      setNotice("该卷没有可编辑的卷纲文件");
      return;
    }
    setVolEdit(v);
    setVolText("");
    setVolErr("");
    setVolLoading(true);
    try {
      const r = await api.readOutline(bookId, v.rel_path);
      setVolText(r.text);
    } catch (e) {
      setVolErr(e instanceof Error ? e.message : "卷纲读取失败");
    } finally {
      setVolLoading(false);
    }
  }

  async function saveVolumeOutline() {
    if (!volEdit?.rel_path) return;
    setVolSaving(true);
    setVolErr("");
    try {
      await api.saveOutline(bookId, volEdit.rel_path, volText);
      setVolEdit(null);
      setNotice("卷纲已保存");
      setReloadKey((k) => k + 1);
    } catch (e) {
      setVolErr(e instanceof Error ? e.message : "卷纲保存失败");
    } finally {
      setVolSaving(false);
    }
  }

  function openCard(c: OutlineBoardCard) {
    // rel_path 由后端从真实卡片文件带出；旧接口没有时退回 canonical 路径
    onOpenCard({
      rel_path: c.rel_path || `02_章纲卡/第${String(c.no).padStart(2, "0")}章.md`,
      name: c.title,
      kind: "card",
      bytes: 0,
      modified: "",
    });
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 全局大纲卡（无边框流式：淡底 + 标题 + ⓘ + 空态） */}
      <div className="shrink-0 px-3 pt-2">
        <div className="rounded-md bg-input px-3 py-2">
          <div className="flex items-center gap-1.5">
            <span className="text-[13px] font-semibold text-ink">
              {board?.global_card?.title ?? "全局大纲"}
            </span>
            <IconInfo size={12} className="text-ink-3" />
          </div>
          <p className="mt-1 text-xs leading-relaxed text-ink-3">
            {board?.global_card?.empty || !board?.global_card?.summary
              ? "暂无大纲内容，点击此处创建"
              : board.global_card.summary}
          </p>
        </div>
      </div>

      {/* 搜索框 + 帮助（旧稿实测：搜索章纲 / 章纲工具说明） */}
      <div className="flex shrink-0 items-center gap-1.5 px-3 pb-1 pt-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索章纲"
          className="min-w-0 flex-1 rounded-md bg-input px-2.5 py-1 text-xs text-ink outline-none placeholder:text-ink-3"
        />
        <button
          className="tool-btn shrink-0"
          title="章纲工具说明"
          onClick={() => setNotice("章纲卡是写手指令：核心信息/场景拍/伏笔，点击条目编辑")}
        >
          ?
        </button>
      </div>

      {/* 顶部工具行：已加载 N 个章纲 | 倒序 */}
      <div className="flex shrink-0 items-center gap-3 px-3 pb-1 pt-1 text-2xs text-ink-3">
        <span>已加载 {board?.loaded_count ?? 0} 个章纲</span>
        <button
          onClick={() => setReverse((v) => !v)}
          className={
            "rounded px-1.5 py-0.5 transition-colors " +
            (reverse ? "bg-active text-accent" : "hover:bg-line/60")
          }
          aria-pressed={reverse}
        >
          倒序{reverse ? "·开" : ""}
        </button>
        {notice && <span className="ml-auto truncate text-accent">{notice}</span>}
      </div>

      {/* 卷卡列表（无边框流式分组） */}
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-5">
        {err && <p className="px-1 py-2 text-xs text-danger">{err}</p>}
        {loading && <p className="px-1 py-2 text-xs text-ink-3">加载中…</p>}
        {!loading && !err && board && volumes.length === 0 && (
          <div className="px-1 py-4">
            <p className="text-xs text-ink-3">暂无卷纲，点下方「添加草纲」开始</p>
            <button
              onClick={() => openAdd(0)}
              className="mt-2 flex w-full items-center justify-center gap-1 rounded-md border border-dashed border-line py-1.5 text-2xs text-ink-3 transition-colors hover:bg-line/40 hover:text-accent"
            >
              <IconPlus size={12} />
              添加草纲
            </button>
          </div>
        )}

        {volumes.map((v) => {
          const isOpen = expanded.has(v.volume_no);
          return (
            <section key={v.volume_no} className="mb-4">
              {/* 卷名 + ⋮ */}
              <div className="group flex items-start gap-1.5">
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-semibold text-ink">
                    {v.volume_no > 0
                      ? `第${v.volume_no}卷${v.name && v.name !== `第${v.volume_no}卷` ? ` · ${v.name}` : ""}`
                      : v.name}
                  </div>
                  {v.summary && (
                    <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-ink-3">
                      {v.summary}
                    </p>
                  )}
                </div>
              </div>

              {/* 元信息：正文 N章 | 目标 X字·Y章（真源没标时显示"未标"，不编造 0） | 章纲 N个 */}
              <p className="mt-1 text-2xs text-ink-3">
                {v.volume_no === 0
                  ? `未归卷正文 ${v.meta?.body_chapters ?? v.meta?.chapters ?? 0}章`
                  : `正文 ${v.meta?.body_chapters ?? v.meta?.chapters ?? 0}章`}
                {" · "}{v.meta?.target_words && v.meta?.target_chapters
                  ? `目标 ${v.meta.target_words.toLocaleString()}字·${v.meta.target_chapters}章`
                  : "目标未标"}
                {" · "}章纲 {v.meta?.cards ?? v.cards?.length ?? 0}个
              </p>

              {/* 卷纲原文可展开预览；「编辑卷纲」是唯一入口，保存直接写回 md */}
              {(v.expand_content || v.rel_path) && (
                <div className="mt-1.5 flex items-center gap-3 text-2xs">
                  {v.expand_content && (
                    <button
                      onClick={() => toggleExpand(v.volume_no)}
                      className="inline-flex items-center gap-0.5 rounded border border-line px-1.5 py-0.5 text-ink-2 hover:border-ink-3 hover:text-accent"
                      aria-expanded={isOpen}
                    >
                      {isOpen ? "收起内容" : "展开内容"}
                      <IconChevronDown
                        size={11}
                        className={"transition-transform " + (isOpen ? "rotate-180" : "")}
                      />
                    </button>
                  )}
                  {v.rel_path && (
                    <button
                      onClick={() => void openVolumeEditor(v)}
                      className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-ink-3 transition-colors hover:bg-line/60 hover:text-accent"
                      title={`编辑 ${v.rel_path}`}
                    >
                      <IconPen size={11} />
                      编辑卷纲
                    </button>
                  )}
                </div>
              )}
              {isOpen && v.expand_content && <VolumeOutlineBody text={v.expand_content} />}

              {/* 章纲条目 */}
              <ul className="mt-2 space-y-1.5">
                {(v.cards ?? [])
                  .filter((c) => !q.trim() || c.title.includes(q.trim()) || (c.summary ?? "").includes(q.trim()))
                  .map((c) => (
                  <li key={`${v.volume_no}-${c.no}`}>
                    <button
                      onClick={() => openCard(c)}
                      data-card-no={c.no}
                      className="w-full rounded-md px-2 py-1.5 text-left transition-colors hover:bg-line/50"
                      title={c.summary || c.title}
                    >
                      <div className="flex items-center gap-1.5">
                        <span className="shrink-0 text-2xs text-ink-3">{String(c.no).padStart(2, "0")}</span>
                        <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">
                          {c.title}
                        </span>
                        <IconMore size={11} className="shrink-0 text-ink-3" />
                      </div>
                      {c.summary && (
                        <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-ink-3">
                          {c.summary}
                        </p>
                      )}
                      {!!c.tags?.length && (
                        <div className="mt-1 flex flex-wrap gap-1">
                          {c.tags.map((t, i) => (
                            <span
                              key={`${t.label}-${i}`}
                              className="rounded bg-input px-1.5 py-0.5 text-2xs text-ink-2"
                            >
                              {t.label} {t.value}
                            </span>
                          ))}
                        </div>
                      )}
                      {c.foreshadow_count > 0 && (
                        <div className="mt-1 flex items-center gap-1 text-2xs text-ink-3">
                          <IconDoc size={11} />
                          伏笔清单 {c.foreshadow_count}
                        </div>
                      )}
                    </button>
                  </li>
                ))}
              </ul>

              {/* 添加草纲（虚线框） */}
              <button
                onClick={() => openAdd(v.volume_no)}
                className="mt-2 flex w-full items-center justify-center gap-1 rounded-md border border-dashed border-line py-1.5 text-2xs text-ink-3 transition-colors hover:bg-line/40 hover:text-accent"
              >
                <IconPlus size={12} />
                添加草纲
              </button>
            </section>
          );
        })}
      </div>

      {volEdit && (
        <div
          className="scrim z-[60] flex items-center justify-center p-3"
          onClick={() => {
            if (!volSaving) setVolEdit(null);
          }}
        >
          <div
            className="dlg flex w-[min(760px,calc(100vw-24px))] flex-col"
            role="dialog"
            aria-label="编辑卷纲"
            onClick={(e) => e.stopPropagation()}
          >
            <EscToClose onClose={() => { if (!volSaving) setVolEdit(null); }} />
            <div className="dlg-head">
              <h3 className="dlg-title">编辑卷纲</h3>
              <span className="dlg-sub">
                第{volEdit.volume_no}卷 · {volEdit.rel_path}
              </span>
              <button
                className="tool-btn ml-auto"
                onClick={() => { if (!volSaving) setVolEdit(null); }}
                aria-label="关闭"
              >
                <IconClose size={14} />
              </button>
            </div>
            <div className="dlg-body flex min-h-0 flex-1 flex-col gap-2 p-3">
              {volErr && <p className="text-xs text-danger">{volErr}</p>}
              {volLoading ? (
                <p className="py-10 text-center text-xs text-ink-3">卷纲读取中…</p>
              ) : (
                <textarea
                  value={volText}
                  onChange={(e) => setVolText(e.target.value)}
                  spellCheck={false}
                  className="min-h-[52vh] w-full resize-y rounded-md border border-line bg-sidebar px-3 py-2 font-serif text-sm leading-relaxed text-ink outline-none focus:border-accent"
                  placeholder="卷纲 Markdown 原文"
                />
              )}
            </div>
            <div className="flex items-center gap-2 border-t border-line px-3 py-2">
              <span className="text-2xs text-ink-3">保存会写回原 md，并自动备份上一版</span>
              <div className="ml-auto flex items-center gap-2">
                <button
                  className="rounded px-2 py-1 text-xs text-ink-3 hover:bg-line/60"
                  onClick={() => setVolEdit(null)}
                  disabled={volSaving}
                >
                  取消
                </button>
                <button
                  className="rounded bg-accent px-3 py-1 text-xs text-white hover:opacity-90 disabled:opacity-40"
                  onClick={() => void saveVolumeOutline()}
                  disabled={volSaving || volLoading}
                >
                  {volSaving ? "保存中…" : "保存卷纲"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {addOpen && (
        <div
          className="scrim z-[60] flex items-center justify-center p-3"
          onClick={() => {
            if (!addBusy) setAddOpen(false);
          }}
        >
          <div
            className="dlg w-[min(420px,calc(100vw-24px))]"
            role="dialog"
            aria-label="添加章纲"
            onClick={(e) => e.stopPropagation()}
          >
            <EscToClose onClose={() => { if (!addBusy) setAddOpen(false); }} />
            <div className="dlg-head">
              <h3 className="dlg-title">添加章纲</h3>
              <span className="dlg-sub">第{addVol}卷 · 写到 outlines/02_章纲卡/</span>
              <button
                className="tool-btn ml-auto"
                onClick={() => { if (!addBusy) setAddOpen(false); }}
                aria-label="关闭"
              >
                <IconClose size={15} />
              </button>
            </div>
            <div className="space-y-2.5 px-4 py-3">
              <label className="block text-xs text-ink-2">
                章号
                <input
                  id="newCardNo"
                  type="number"
                  min={1}
                  max={9999}
                  value={addNo}
                  onChange={(e) => setAddNo(Number(e.target.value))}
                  className="field field-xs mt-1 w-full"
                />
              </label>
              <label className="block text-xs text-ink-2">
                章名
                <input
                  id="newCardTitle"
                  value={addTitle}
                  onChange={(e) => setAddTitle(e.target.value)}
                  placeholder="如：夜行"
                  className="field field-xs mt-1 w-full"
                />
              </label>
              {addErr && <p className="text-2xs text-danger" role="alert">{addErr}</p>}
              <p className="text-2xs leading-relaxed text-ink-3">
                只新建章纲卡文件，不生成正文；创建后可在卡片板点开编辑。
              </p>
            </div>
            <div className="dlg-foot">
              <button className="btn-quiet" onClick={() => { if (!addBusy) setAddOpen(false); }}>取消</button>
              <button className="btn-primary" disabled={addBusy} onClick={() => void createCard()}>
                {addBusy ? "创建中…" : "创建章纲卡"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
