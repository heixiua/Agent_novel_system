import { useEffect, useMemo, useState } from "react";
import { IconClose } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";
import { applyTextDiffBlocks, buildTextDiffBlocks } from "./aiTextDiff";

/**
 * AI 文本处理结果确认。
 *
 * 去AI味：按句展示「原文 / 候选」，默认全部替换，可逐句保留；
 * 标题：只展示建议标题，采用才写回章节标题。
 *
 * 不用 window.confirm：WebView 原生弹窗会在标题栏露出 127.0.0.1:端口。
 */
export function AiTextReviewDialog({
  kind,
  original,
  candidate,
  onApply,
  onClose,
}: {
  kind: "deai" | "title";
  original: string;
  candidate: string;
  onApply: (next: string) => void | Promise<void>;
  onClose: () => void;
}) {
  const blocks = useMemo(
    () => (kind === "deai" ? buildTextDiffBlocks(original, candidate) : []),
    [kind, original, candidate],
  );
  const [selected, setSelected] = useState<boolean[]>(() => blocks.map(() => true));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSelected(blocks.map(() => true));
  }, [blocks]);

  const selectedCount = selected.filter(Boolean).length;
  const isTitle = kind === "title";

  async function apply() {
    if (busy) return;
    setBusy(true);
    try {
      const next = isTitle ? candidate : applyTextDiffBlocks(original, candidate, blocks, selected);
      await onApply(next);
    } finally {
      setBusy(false);
    }
  }

  function setOne(index: number, value: boolean) {
    setSelected((prev) => prev.map((item, i) => (i === index ? value : item)));
  }

  return (
    <div className="scrim z-[70] flex items-center justify-center p-3" onClick={onClose}>
      <div
        className="dlg flex w-[min(940px,calc(100vw-24px))] flex-col overflow-hidden"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-label={isTitle ? "采用章节标题" : "去AI味逐句确认"}
        style={{ maxHeight: "min(820px,92vh)" }}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head flex-wrap">
          <h3 className="dlg-title mr-1">{isTitle ? "采用章节标题" : "去AI味 · 逐句确认"}</h3>
          <span className="dlg-sub">
            {isTitle ? "采用后写入章节标题，不改正文" : "只替换你选中的句子；不自动保存"}
          </span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        {isTitle ? (
          <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
            <div className="mb-1 text-2xs text-ink-3">建议标题</div>
            <div className="stat-well whitespace-pre-wrap p-4 font-serif text-lg leading-relaxed text-ink">
              {candidate || "（模型没有返回标题）"}
            </div>
            {original && (
              <p className="mt-2 text-2xs text-ink-3">
                当前标题：<span className="text-ink-2">{original}</span>
              </p>
            )}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2 text-2xs text-ink-3">
              <span>
                共 {blocks.length} 处改动，已选 <span className="mono-num text-ink">{selectedCount}</span> 处替换
              </span>
              <span className="text-ink-3">默认全部替换；不想改的句子点「保留原文」</span>
              <div className="ml-auto flex gap-1.5">
                <button className="btn-ghost" onClick={() => setSelected(blocks.map(() => true))}>
                  全部替换
                </button>
                <button className="btn-ghost" onClick={() => setSelected(blocks.map(() => false))}>
                  全部保留
                </button>
              </div>
            </div>
            <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
              {blocks.length === 0 ? (
                <div className="rounded-md border border-line bg-paper px-4 py-6 text-center text-xs text-ink-3">
                  候选与原文没有可定位的句子差异，正文不会变。
                </div>
              ) : (
                <div className="space-y-3">
                  {blocks.map((block, index) => {
                    const replace = selected[index] ?? false;
                    return (
                      <div key={block.id} className="rounded-md border border-line bg-paper p-3">
                        <div className="mb-2 flex items-center gap-2 text-2xs">
                          <span className="text-ink-3">第 {index + 1} 处</span>
                          <span className={"rounded px-1.5 py-0.5 " + (replace ? "bg-accent-soft text-accent" : "bg-line/60 text-ink-2")}>
                            {replace ? "将替换" : "保留原文"}
                          </span>
                        </div>
                        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                          <div className="min-w-0">
                            <div className="mb-1 text-2xs text-ink-3">原文</div>
                            <div className="stat-well max-h-[240px] overflow-y-auto whitespace-pre-wrap p-3 font-serif text-[13px] leading-[1.9] text-ink">
                              {block.original || "（新增句子）"}
                            </div>
                          </div>
                          <div className="min-w-0">
                            <div className="mb-1 text-2xs text-ink-3">候选</div>
                            <div className="stat-well max-h-[240px] overflow-y-auto whitespace-pre-wrap p-3 font-serif text-[13px] leading-[1.9] text-ink">
                              {block.candidate || "（删除这句）"}
                            </div>
                          </div>
                        </div>
                        <div className="mt-2 flex gap-1.5">
                          <button
                            className={"chip" + (replace ? " is-on" : "")}
                            onClick={() => setOne(index, true)}
                            aria-pressed={replace}
                          >
                            替换这句
                          </button>
                          <button
                            className={"chip" + (!replace ? " is-on" : "")}
                            onClick={() => setOne(index, false)}
                            aria-pressed={!replace}
                          >
                            保留原文
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        )}

        <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-4 py-2.5">
          <button className="btn-primary" onClick={() => void apply()} disabled={busy || (isTitle ? !candidate.trim() : blocks.length === 0)}>
            {busy ? "应用中…" : isTitle ? "采用并保存" : `应用（${selectedCount}/${blocks.length} 处替换）`}
          </button>
          <button className="btn-ghost" onClick={onClose} disabled={busy}>
            取消
          </button>
          <span className="ml-auto text-2xs text-ink-3">
            {isTitle ? "只改标题，不改正文" : "应用后仍需点「保存」；可用文内「撤回」回退"}
          </span>
        </div>
      </div>
    </div>
  );
}
