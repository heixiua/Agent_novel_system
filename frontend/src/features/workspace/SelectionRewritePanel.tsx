import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";

export type SelectionRewriteMode = "rewrite" | "polish" | "compress" | "expand";

const MODES: { key: SelectionRewriteMode; label: string; tip: string }[] = [
  { key: "rewrite", label: "改写", tip: "换一种说法，保留事实与口吻" },
  { key: "polish", label: "润色", tip: "只顺句子，不改变情节" },
  { key: "compress", label: "压缩", tip: "删冗余，保留关键信息" },
  { key: "expand", label: "扩写", tip: "补细节与动作，不新增情节" },
];

/**
 * 选中段改写：原文 / 候选对照，只有点「采用」才替换选区。
 *
 * 不写文件、不自动保存；候选为空时不显示假内容。
 */
export function SelectionRewritePanel({
  mode,
  onMode,
  selected,
  candidate,
  instruction,
  onInstruction,
  onRun,
  onApply,
  onClose,
  running,
  error,
}: {
  mode: SelectionRewriteMode;
  onMode: (m: SelectionRewriteMode) => void;
  selected: string;
  candidate: string;
  instruction: string;
  onInstruction: (v: string) => void;
  onRun: () => void;
  onApply: () => void;
  onClose: () => void;
  running: boolean;
  error?: string;
}) {
  const selectedChars = selected.replace(/\s/g, "").length;
  const candidateChars = candidate.replace(/\s/g, "").length;

  return (
    <div className="scrim z-[64] flex items-center justify-center p-3" onClick={onClose}>
      <div
        className="dlg flex w-[min(820px,calc(100vw-24px))] flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="选中段改写"
        style={{ maxHeight: "min(760px,90vh)" }}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head flex-wrap">
          <h3 className="dlg-title mr-1">选中段改写</h3>
          <span className="dlg-sub">只替换选区，不自动保存</span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-4 py-2">
          {MODES.map((m) => (
            <button
              key={m.key}
              className={"chip" + (mode === m.key ? " is-on" : "")}
              onClick={() => onMode(m.key)}
              aria-pressed={mode === m.key}
              title={m.tip}
            >
              {m.label}
            </button>
          ))}
          <span className="ml-auto text-2xs text-ink-3">选中 {selectedChars} 字</span>
        </div>

        <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
          <div className="mb-2">
            <label className="mb-1 block text-2xs text-ink-3" htmlFor="rewrite-instruction">
              改写要求（可空；空则按当前动作用默认指令）
            </label>
            <div className="flex items-center gap-2">
              <input
                id="rewrite-instruction"
                value={instruction}
                onChange={(e) => onInstruction(e.target.value.slice(0, 200))}
                placeholder="例：更克制，少用判断句，保留画面"
                className="min-w-0 flex-1 rounded-md border border-line bg-paper px-2.5 py-1.5 text-xs text-ink outline-none placeholder:text-ink-3 focus:border-accent/40"
                disabled={running}
              />
              <button className="btn-primary shrink-0" onClick={onRun} disabled={running || !selected.trim()}>
                {running ? "生成中…" : candidate ? "重试" : "生成候选"}
              </button>
            </div>
            <div className="mt-1 text-right text-2xs text-ink-3">{instruction.length}/200</div>
          </div>

          {error && (
            <div className="mb-2 rounded-md bg-danger/10 px-3 py-2 text-xs leading-relaxed text-danger">{error}</div>
          )}

          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            <div className="min-w-0">
              <div className="mb-1 flex items-center text-2xs text-ink-3">
                <span>原文</span>
                <span className="ml-auto">{selectedChars} 字</span>
              </div>
              <div className="stat-well max-h-[340px] overflow-y-auto whitespace-pre-wrap p-3 font-serif text-[13px] leading-[1.9] text-ink">
                {selected || "（未选中）"}
              </div>
            </div>
            <div className="min-w-0">
              <div className="mb-1 flex items-center text-2xs text-ink-3">
                <span>候选</span>
                <span className="ml-auto">{candidate ? `${candidateChars} 字` : "—"}</span>
              </div>
              <div className="stat-well max-h-[340px] overflow-y-auto whitespace-pre-wrap p-3 font-serif text-[13px] leading-[1.9] text-ink">
                {candidate || (running ? "正在生成…" : "点「生成候选」后在这里对照；不会自动替换。")}
              </div>
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2 border-t border-line px-4 py-2.5">
          <button className="btn-primary" onClick={onApply} disabled={running || !candidate.trim()}>
            采用（只替换选区）
          </button>
          <button className="btn-ghost" onClick={onRun} disabled={running || !selected.trim()}>
            重试
          </button>
          <button className="btn-ghost" onClick={onClose}>
            取消
          </button>
          <span className="ml-auto text-2xs text-ink-3">采用后仍需点保存；可用文内「撤回」回退</span>
        </div>
      </div>
    </div>
  );
}
