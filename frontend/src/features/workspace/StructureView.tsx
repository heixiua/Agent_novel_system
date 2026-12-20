/**
 * 小说架构视图（顶栏「小说架构」入口）。
 *
 * 审查 P1（#3）：原来点这个按钮只改高亮，主内容区仍是章节编辑器。
 * 这里给一个真正可看的全局视图：篇幅分布、章节状态、设定资产计数。
 * 数据全部来自上层已加载的 chapters / assets，不额外打接口。
 */
import type { Asset, Chapter } from "@/api/types";

type Props = {
  bookName: string;
  chapters: Chapter[];
  counts: Record<string, number>;
  assets: Asset[];
};

const STATUS_TEXT: Record<string, string> = {
  draft: "草稿",
  review: "未过审",
  sealed: "已封",
};

export function StructureView({ bookName, chapters, counts, assets }: Props) {
  const total = chapters.reduce((n, c) => n + (c.word_count || 0), 0);
  const written = chapters.filter((c) => (c.word_count || 0) > 0);
  const avg = written.length ? Math.round(total / written.length) : 0;
  const maxWords = Math.max(1, ...chapters.map((c) => c.word_count || 0));
  const byStatus = chapters.reduce<Record<string, number>>((acc, c) => {
    acc[c.status || "draft"] = (acc[c.status || "draft"] || 0) + 1;
    return acc;
  }, {});
  const kindRows = Object.entries(counts).filter(([, n]) => n > 0);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b border-line px-6 py-3">
        <h2 className="font-serif text-[15px] font-semibold text-ink">{bookName} · 小说架构</h2>
        <p className="mt-0.5 text-2xs text-ink-3">
          {chapters.length} 章 · {total.toLocaleString()} 字 · 平均 {avg.toLocaleString()} 字/章
        </p>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
        {/* 章节状态 */}
        <section className="mb-6">
          <h3 className="mb-2 text-xs font-medium text-ink-2">章节状态</h3>
          <div className="flex flex-wrap gap-3">
            {Object.entries(byStatus).map(([k, n]) => (
              <div key={k} className="rounded border border-line px-3 py-2">
                <div className="text-lg leading-none text-ink">{n}</div>
                <div className="mt-1 text-2xs text-ink-3">{STATUS_TEXT[k] || k}</div>
              </div>
            ))}
            {chapters.length === 0 && <p className="text-xs text-ink-3">还没有章节</p>}
          </div>
        </section>

        {/* 篇幅分布 */}
        <section className="mb-6">
          <h3 className="mb-2 text-xs font-medium text-ink-2">篇幅分布（每章字数）</h3>
          <div className="flex max-h-40 items-end gap-[3px] overflow-x-auto pb-1">
            {chapters.map((c) => {
              const h = Math.max(2, Math.round(((c.word_count || 0) / maxWords) * 100));
              return (
                <div
                  key={c.number}
                  title={`第${c.number}章 ${c.title || ""} · ${(c.word_count || 0).toLocaleString()} 字`}
                  className="w-2 shrink-0 rounded-sm bg-accent/60"
                  style={{ height: `${h}px` }}
                />
              );
            })}
            {chapters.length === 0 && <p className="text-xs text-ink-3">暂无数据</p>}
          </div>
        </section>

        {/* 设定资产 */}
        <section className="mb-6">
          <h3 className="mb-2 text-xs font-medium text-ink-2">设定资产</h3>
          {kindRows.length === 0 ? (
            <p className="text-xs text-ink-3">还没有设定条目</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {kindRows.map(([k, n]) => (
                <span key={k} className="rounded border border-line px-2 py-1 text-2xs text-ink-2">
                  {k} <span className="text-ink-3">{n}</span>
                </span>
              ))}
            </div>
          )}
          {assets.length > 0 && (
            <ul className="mt-2 flex flex-col gap-1">
              {assets.slice(0, 6).map((a) => (
                <li key={a.id} className="truncate text-2xs text-ink-3">
                  {a.kind} · {a.name}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* 空白章提醒 */}
        {chapters.some((c) => (c.word_count || 0) === 0) && (
          <p className="text-2xs leading-relaxed text-ink-3">
            有 {chapters.filter((c) => (c.word_count || 0) === 0).length} 章还是空的，点左栏章号可直接去写。
          </p>
        )}
      </div>
    </div>
  );
}
