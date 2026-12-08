import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { IconCheck, IconClose, IconDoc, IconRefresh, IconSparkle } from "@/components/icons";
import { AssetExtractDialog } from "@/features/assets/AssetExtractDialog";

/**
 * 档案面板（照旧稿「第1章·档案」「孙茂·档案」实测）
 *
 * 结构：
 *   顶栏：标题 + [×]
 *   对应：[第1章 第1章 诈冒] 胶囊
 *   tab：时间线(N) / 数值与物品
 *   条目：`[标签] 内容` —— 标签是灰底小胶囊（梗概/变化/状态/关系/位置/时间/伏笔）
 *   底部：来源标注（canon/xxx.json）
 *
 * 数据全部来自后端 /archive/*，装配自 canon 真源，不是编造。
 */
type Section = { tag: string; text: string; source: string };

export function ArchivePanel({
  bookId,
  kind,
  target,
  onClose,
  onAssetsChanged,
}: {
  bookId: string;
  kind: "chapter" | "character";
  /** chapter 传章号；character 传角色名 */
  target: number | string;
  onClose: () => void;
  onAssetsChanged?: () => void;
}) {
  const [data, setData] = useState<{
    title?: string;
    subject?: string;
    sections?: Section[];
    sources?: string[];
    empty?: boolean;
    error?: string;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"timeline" | "values">("timeline");
  const [version, setVersion] = useState(0);
  const [rebuilding, setRebuilding] = useState(false);
  const [msg, setMsg] = useState("");
  // 文档大纲树（旧稿：左侧可收起的大纲导航，点条目滚动定位）
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [extractOpen, setExtractOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      try {
        const r =
          kind === "chapter"
            ? await api.getChapterArchive(bookId, target as number)
            : await api.getCharacterArchive(bookId, target as string);
        if (alive) setData(r as typeof data);
      } catch (e) {
        if (alive) setData({ error: e instanceof Error ? e.message : "加载失败" });
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, kind, target, version]);

  const sections = data?.sections ?? [];
  const n = sections.length;
  /** 数值与物品：后端在 sections 里新增 tag='数值与物品' 的段（与「时间线」共用条目渲染） */
  const values = sections.filter((s) => s.tag === "数值与物品");

  const renderItems = (arr: Section[], prefix: string) => (
    <div className="space-y-2.5">
      {arr.map((s, i) => (
        <div key={`${s.tag}-${i}`} id={`archive-sec-${prefix}-${i}`} className="flex gap-2 scroll-mt-2">
          <span
            className="mt-0.5 h-fit shrink-0 rounded px-1.5 py-0.5 text-2xs"
            style={{ background: "rgb(var(--well))", color: "rgb(var(--ink-2))" }}
          >
            {s.tag}
          </span>
          <div
            className="min-w-0 flex-1 whitespace-pre-wrap text-xs leading-relaxed"
            style={{ color: "rgb(var(--ink))" }}
          >
            {s.text}
          </div>
        </div>
      ))}
    </div>
  );

  /** 当前 tab 的条目（大纲与内容共用） */
  const activeSections = tab === "timeline" ? sections : values;

  function jumpTo(i: number) {
    document.getElementById(`archive-sec-${tab}-${i}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function rebuild() {
    if (rebuilding) return;
    setRebuilding(true);
    setMsg("");
    try {
      const r = await api.rebuildArchive(bookId);
      setMsg(`已整理：${r.chapters} 章 / ${r.characters} 角色`);
      setVersion((v) => v + 1);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "整理失败");
    } finally {
      setRebuilding(false);
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 顶栏 */}
      <div className="flex shrink-0 items-center gap-3 border-b border-line px-6 py-2.5">
        <IconDoc size={14} className="text-ink-3" />
        <h2 className="text-[15px] font-medium" style={{ color: "rgb(var(--ink))" }}>
          {data?.title ?? "档案"}
        </h2>
        <span className="text-2xs text-ink-3">
          {loading ? "加载中…" : data?.error ? data.error : `${n} 类`}
        </span>
        <button
          onClick={() => setOutlineOpen((v) => !v)}
          className="ml-auto rounded px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/60"
          title={outlineOpen ? "收起文档大纲" : "展开文档大纲"}
          aria-label={outlineOpen ? "收起文档大纲" : "展开文档大纲"}
        >
          文档大纲
        </button>
        {kind === "chapter" && (
          <button
            onClick={() => setExtractOpen(true)}
            className="flex items-center gap-1 rounded px-2 py-0.5 text-2xs text-accent hover:bg-active"
            title="从本章提炼设定候选（只出候选，勾选后才入库）"
          >
            <IconSparkle size={12} />
            提炼设定
          </button>
        )}
        <button onClick={onClose} className="tool-btn" aria-label="关闭">
          <IconClose size={15} />
        </button>
      </div>

      {/* 对应 + tab */}
      <div className="shrink-0 px-6 pt-3">
        <div className="mb-3 flex items-center gap-2">
          <span className="text-2xs text-ink-3">对应</span>
          <span className="rounded-full bg-active px-2.5 py-0.5 text-2xs text-accent">
            {data?.subject ?? String(target)}
          </span>
        </div>
        <div className="flex gap-4 text-xs">
          {(
            [
              ["timeline", `时间线 (${n})`],
              ["values", "数值与物品"],
            ] as ["timeline" | "values", string][]
          ).map(([k, label]) => (
            <button
              key={k}
              onClick={() => setTab(k)}
              className={
                "border-b-2 pb-1 transition-colors " +
                (tab === k
                  ? "border-accent font-medium text-accent"
                  : "border-transparent text-ink-3 hover:text-ink")
              }
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* 左纲右内容 */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* 文档大纲树（旧稿：左侧可收起，点条目滚动定位） */}
        {outlineOpen && (
          <div className="w-[150px] shrink-0 overflow-y-auto border-r border-line bg-sidebar/50 px-2 py-3">
            <p className="mb-2 px-1 text-2xs font-medium text-ink-3">文档大纲</p>
            <div className="mb-1 px-1 text-xs text-ink" title={data?.title}>
              {data?.subject ?? String(target)}
            </div>
            {activeSections.length === 0 ? (
              <p className="px-1 text-2xs text-ink-3">暂无条目</p>
            ) : (
              <ul className="space-y-0.5">
                {activeSections.map((s, i) => (
                  <li key={`${s.tag}-${i}`}>
                    <button
                      onClick={() => jumpTo(i)}
                      className="w-full truncate rounded px-1.5 py-1 text-left text-2xs text-ink-2 hover:bg-active hover:text-accent"
                      title={s.text.slice(0, 60)}
                    >
                      {s.tag}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* 内容 */}
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-10 pt-3">
          {tab === "timeline" ? (
            <>
              {!loading && sections.length === 0 && (
                <div className="py-6 text-sm text-ink-3">
                  <p className="mb-2">本章还没有档案数据。</p>
                  <button
                    type="button"
                    onClick={() => void rebuild()}
                    disabled={rebuilding}
                    className="rounded-md bg-accent px-3 py-1.5 text-xs text-white disabled:opacity-40"
                  >
                    {rebuilding ? "整理中…" : "整理全书档案"}
                  </button>
                  {msg && <p className="mt-2 text-2xs text-accent">{msg}</p>}
                </div>
              )}
              {renderItems(sections, "timeline")}
            </>
          ) : (
            <>
              {!loading && values.length === 0 && (
                <p className="py-6 text-sm text-ink-3">本档案暂无数值与物品记录</p>
              )}
              {renderItems(values, "values")}
            </>
          )}

          {/* 来源标注（透明可追溯，不骗人）—— 两个 tab 共用 */}
          {!!data?.sources?.length && (
            <p className="mt-6 border-t border-line pt-3 text-2xs text-ink-3">
              数据来源：{data.sources.join("、")}
            </p>
          )}
        </div>
      </div>

      {/* 底部操作 */}
      <div className="flex shrink-0 items-center gap-3 border-t border-line px-6 py-2">
        <span className="flex items-center gap-1 text-2xs text-accent">
          <IconCheck size={11} />
          {loading ? "" : data?.error ? "" : "已读取"}
        </span>
        <span className="ml-auto flex items-center gap-1 text-2xs text-ink-3">
          <IconRefresh size={10} />
          {kind === "chapter" ? "章节档案" : "角色档案"}
        </span>
      </div>

      {extractOpen && kind === "chapter" && (
        <AssetExtractDialog
          bookId={bookId}
          chapter={Number(target)}
          onClose={() => setExtractOpen(false)}
          onAssetsChanged={onAssetsChanged}
        />
      )}
    </div>
  );
}
