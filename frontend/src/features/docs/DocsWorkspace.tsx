import { ArchivePanel } from "@/features/archive/ArchivePanel";
import { IconClose, IconDoc } from "@/components/icons";
import { getOfficialDoc } from "@/features/docs/officialDocs";

/**
 * 文档多开 tab 详情区（照旧稿文档 tab 实测 2026-12-01）
 *
 * 旧稿实测：点开多个文档后，详情区顶部是多开 tab 栏
 *   `直白开篇 ×` `孙茂 ×` `001-第1章 诈冒 ×` `时间线 ×` —— 可切换、可 × 关闭。
 * 我方复用 ArchivePanel 渲染每个 tab 的内容（章节档案/角色档案），只加一层 tab 栏容器。
 */
export type ArchiveTab =
  | { kind: "chapter"; n: number; label: string }
  | { kind: "character"; name: string; label: string }
  | { kind: "official"; name: string; label: string };

export function DocsWorkspace({
  bookId,
  tabs,
  active,
  onActivate,
  onClose,
  onCloseAll,
  onAssetsChanged,
}: {
  bookId: string;
  tabs: ArchiveTab[];
  active: number;
  onActivate: (i: number) => void;
  onClose: (i: number) => void;
  onCloseAll: () => void;
  onAssetsChanged?: () => void;
}) {
  const cur = tabs[active];

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {/* 多开 tab 栏（旧稿：可切换 + × 关闭） */}
      {tabs.length > 0 && (
        <div className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line bg-sidebar px-2 py-1.5">
          {tabs.map((t, i) => (
            <div
              key={`${t.kind}-${t.label}-${i}`}
              className={`group flex shrink-0 items-center gap-1 rounded px-2 py-0.5 text-2xs ${
                i === active ? "bg-active text-accent" : "text-ink-3 hover:bg-line/60"
              }`}
            >
              <button onClick={() => onActivate(i)} className="flex items-center gap-1" title={t.label}>
                <IconDoc size={11} />
                <span className="max-w-[140px] truncate">{t.label}</span>
              </button>
              <button onClick={() => onClose(i)} className="opacity-60 hover:opacity-100" aria-label={`关闭 ${t.label}`}>
                <IconClose size={10} />
              </button>
            </div>
          ))}
          <button onClick={onCloseAll} className="ml-auto shrink-0 text-2xs text-ink-3 hover:text-ink" title="关闭全部">
            关闭全部
          </button>
        </div>
      )}

      {/* 当前 tab 内容 */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {!cur ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-ink-3">
            <IconDoc size={28} />
            <p className="text-xs">从左侧文档树点开文档或档案</p>
            <p className="text-2xs">可同时打开多个，顶部标签切换</p>
          </div>
        ) : cur.kind === "official" ? (
          <OfficialDoc name={cur.name} />
        ) : (
          <ArchivePanel
            bookId={bookId}
            kind={cur.kind}
            target={cur.kind === "chapter" ? cur.n : cur.name}
            onClose={() => onClose(active)}
            onAssetsChanged={onAssetsChanged}
          />
        )}
      </div>
    </div>
  );
}

/** 文风样张（内置自撰内容，只读） */
function OfficialDoc({ name }: { name: string }) {
  const doc = getOfficialDoc(name);
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-2.5">
        <IconDoc size={15} />
        <span className="text-[15px] font-medium text-ink">{name}</span>
        <span className="rounded bg-input px-1.5 py-0.5 text-2xs text-ink-3">只读</span>
        {doc?.captured && <span className="text-2xs text-accent">内置</span>}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        <p className="whitespace-pre-wrap font-serif text-sm leading-relaxed text-ink">
          {doc?.content ?? "（该样张暂未收录）"}
        </p>
      </div>
    </div>
  );
}
