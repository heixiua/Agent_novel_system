import { useState } from "react";
import { IconClose, IconGear, IconSparkle } from "@/components/icons";

/**
 * 设定 / 角色 / 悬念 三张卡共用的操作行（照马良点击响应实测 2026-12-04）
 *
 * 马良的四个按钮都是「先弹小窗，再决定」，不是点一下直接跑：
 *   `?` / 「X卡怎么填」→ 288×199 帮助卡（三句话 + 查看字段说明）
 *   「交给助手」     → 242×229 五项菜单，「选择后先填入右侧助手，检查后再发送」
 *   「AI 智能补全」  → 320×122 要求输入窗：输入要求 → Enter 生成；生成中 Escape 停止；
 *                      结果填进卡片但不保存（必须人点保存）
 *   「插图 / 立绘」  → 图片管理是订阅专属 → 付费门
 *
 * 这里把三张卡的这套交互收在一处，避免三份实现漂移。
 */
export type HandoffItem = { label: string; prompt: string };

export function CardToolbar({
  helpLabel,
  helpTitle,
  helpLines,
  handoffItems,
  onHandoff,
  aiTitle,
  aiHint,
  aiModel,
  onAi,
  aiBusy,
  imageLabel,
  gateText,
  onUpgrade,
  onClose,
  onSave,
  saving,
}: {
  /** 帮助按钮文案：设定卡是 `?`，角色/悬念卡是「角色卡怎么填」 */
  helpLabel: string;
  helpTitle: string;
  helpLines: string[];
  handoffItems: HandoffItem[];
  onHandoff?: (text: string) => void;
  aiTitle: string;
  aiHint: string;
  /** 模型名（马良显示「深度探索者V4闪电版」）；不传则显示"默认模型" */
  aiModel?: string;
  /** 用户填的要求 → 真实生成（成功后由调用方把文本填进卡片） */
  onAi: (instruction: string) => Promise<void>;
  aiBusy: boolean;
  imageLabel: string;
  gateText: string;
  onUpgrade?: () => void;
  onClose: () => void;
  onSave: () => void;
  saving: boolean;
}) {
  const [pop, setPop] = useState<{ type: "help" | "handoff" | "ai" | "gate"; x: number; y: number } | null>(
    null,
  );
  const [aiInput, setAiInput] = useState("");
  const [helpMore, setHelpMore] = useState(false);

  function openAt(e: React.MouseEvent, type: "help" | "handoff" | "ai" | "gate") {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setPop({ type, x: r.left, y: r.bottom + 6 });
  }

  const boxStyle: React.CSSProperties = {
    position: "fixed",
    left: pop?.x ?? 0,
    top: pop?.y ?? 0,
    // 玻璃小窗：马良这三个弹窗是纯白底 + 细边，我方改半透明玻璃，
    // 尺寸照旧（帮助 288 / 交接 242 / AI 320），只换材质。
    background: "rgb(252 250 244 / 0.9)",
    backdropFilter: "blur(18px) saturate(1.25)",
    WebkitBackdropFilter: "blur(18px) saturate(1.25)",
    borderRadius: 12,
    boxShadow:
      "0 20px 46px -14px rgba(58,48,34,0.30), 0 2px 6px rgba(58,48,34,0.10), inset 0 1px 0 rgba(255,255,255,0.95)",
    zIndex: 86,
  };

  // 操作行按钮：马良实测「全是胶囊」——高 28、border-radius 999px、字号 12、padding 0 12（保存 0 16）
  const act =
    "inline-flex h-7 items-center gap-1 rounded-full px-3 text-[12px] transition-colors hover:bg-line/50 disabled:opacity-40";

  async function runAi() {
    if (!aiInput.trim() || aiBusy) return;
    await onAi(aiInput.trim());
    setAiInput("");
    setPop(null);
  }

  return (
    <div className="flex flex-1 items-center gap-1.5">
      <button
        onClick={(e) => openAt(e, "help")}
        title={helpTitle}
        className="inline-flex h-7 w-7 items-center justify-center rounded-full text-[12px] text-ink-3 transition-colors hover:bg-line/50"
      >
        {helpLabel}
      </button>
      <button
        onClick={(e) => openAt(e, "handoff")}
        disabled={!onHandoff}
        title={onHandoff ? "把当前卡片交给右侧 AI 会话继续写" : "右侧会话不可用"}
        className={`${act} text-ink-2`}
      >
        <IconGear size={12} />
        交给助手
      </button>
      <button
        onClick={(e) => openAt(e, "ai")}
        disabled={aiBusy || saving}
        className={`${act} text-ink-2`}
      >
        <IconSparkle size={12} />
        {aiBusy ? "补全中…" : "AI 智能补全"}
      </button>
      <button
        onClick={(e) => openAt(e, "gate")}
        title={`${imageLabel}（订阅功能）`}
        className={`${act} text-ink-2`}
      >
        {imageLabel}
      </button>
      <div className="ml-auto flex items-center gap-1.5">
        <button onClick={onClose} className={`${act} text-ink-3`}>
          取消
        </button>
        <button
          onClick={onSave}
          disabled={saving}
          className="inline-flex h-7 items-center rounded-full px-4 text-[12px] text-white transition-opacity hover:opacity-90 disabled:opacity-40"
          style={{
            background: "rgb(52 84 71)",
            boxShadow: "inset 0 1px 0 rgba(255,255,255,0.18), 0 1px 2px rgba(30,50,40,0.3)",
          }}
        >
          {saving ? "保存中" : "保存更改"}
        </button>
      </div>

      {pop && (
        <>
          <div className="fixed inset-0 z-[85]" onClick={() => setPop(null)} />
          {pop.type === "help" && (
            <div style={{ ...boxStyle, width: 288 }} className="px-3 py-2.5">
              <p className="mb-1.5 text-xs font-medium" style={{ color: "rgb(51 52 56)" }}>
                {helpTitle}
              </p>
              {helpLines.map((l) => (
                <p key={l} className="mb-1 text-2xs leading-relaxed" style={{ color: "rgb(92 93 97)" }}>
                  {l}
                </p>
              ))}
              {helpMore && (
                <div
                  className="mt-1.5 rounded px-2 py-1.5 text-2xs leading-relaxed"
                  style={{ background: "rgb(245 242 236)", color: "rgb(92 93 97)" }}
                >
                  名称与类型决定它属于哪一类；简述是装配给 AI 的那一两句；详述放长篇背景。
                  别名用于正文里换称呼时仍能对上；核心属性放稳定事实（年龄/势力/距离）；
                  不确定的、可能随剧情变化的，写在详述里，不要写成属性。
                </div>
              )}
              <div className="mt-1 flex items-center gap-3">
                <button
                  className="text-2xs text-accent"
                  onClick={() => setHelpMore((v) => !v)}
                >
                  {helpMore ? "收起字段说明" : "查看字段说明"}
                </button>
                <button className="ml-auto text-2xs text-ink-3" onClick={() => setPop(null)}>
                  知道了
                </button>
              </div>
            </div>
          )}

          {pop.type === "handoff" && (
            <div style={{ ...boxStyle, width: 242 }} className="py-1">
              {handoffItems.map((it) => (
                <button
                  key={it.label}
                  onClick={() => {
                    onHandoff?.(it.prompt);
                    setPop(null);
                  }}
                  className="block w-full px-3 py-1.5 text-left text-xs hover:bg-line/40"
                  style={{ color: "rgb(51 52 56)" }}
                >
                  {it.label}
                </button>
              ))}
              <p className="mt-1 border-t px-3 py-1.5 text-2xs leading-relaxed" style={{ borderColor: "rgb(238 236 230)", color: "rgb(108 109 114)" }}>
                选择后先填入右侧助手，检查后再发送。
              </p>
            </div>
          )}

          {pop.type === "ai" && (
            <div style={{ ...boxStyle, width: 320 }} className="px-3 py-2.5">
              <p className="text-xs font-medium" style={{ color: "rgb(51 52 56)" }}>
                {aiTitle}
              </p>
              <p className="mb-1.5 text-2xs leading-relaxed" style={{ color: "rgb(108 109 114)" }}>
                {aiHint}
              </p>
              <input
                autoFocus
                value={aiInput}
                onChange={(e) => setAiInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void runAi();
                  } else if (e.key === "Escape") {
                    setPop(null);
                  }
                }}
                placeholder="补全要求，如：补背景与使用限制"
                className="w-full rounded px-2 py-1 text-xs outline-none"
                style={{ background: "rgb(245 244 239)", color: "rgb(51 52 56)" }}
              />
              <div className="mt-1.5 flex items-center gap-2">
                <span className="text-2xs text-ink-3">{aiModel || "默认模型"}</span>
                <button
                  onClick={() => void runAi()}
                  disabled={!aiInput.trim() || aiBusy}
                  className="ml-auto rounded px-3 py-1 text-2xs text-white disabled:opacity-40"
                  style={{ background: "rgb(52 84 71)" }}
                >
                  {aiBusy ? "生成中…" : "生成"}
                </button>
              </div>
            </div>
          )}

          {pop.type === "gate" && (
            <div style={{ ...boxStyle, width: 300 }} className="px-3 py-2.5">
              <p className="mb-2 text-2xs leading-relaxed" style={{ color: "rgb(92 93 97)" }}>
                {gateText}
              </p>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => {
                    setPop(null);
                    onUpgrade?.();
                  }}
                  disabled={!onUpgrade}
                  title={onUpgrade ? "打开订阅入口" : "当前部署未配置订阅"}
                  className="rounded px-2.5 py-1 text-2xs text-white disabled:opacity-40"
                  style={{ background: "rgb(52 84 71)" }}
                >
                  立即升级订阅
                </button>
                <button onClick={() => setPop(null)} className="text-2xs text-ink-3">
                  知道了
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** 卡片右上角的三个窗口按钮（马良：最小化 / 最大化 / 关闭，各 30×30） */
export function CardWindowButtons({
  maximized,
  onToggleMax,
  onMinimize,
  onClose,
}: {
  maximized: boolean;
  onToggleMax: () => void;
  onMinimize?: () => void;
  onClose: () => void;
}) {
  return (
    <div className="ml-auto flex items-center gap-1">
      {onMinimize && (
        <button className="tool-btn" title="最小化" onClick={onMinimize}>
          －
        </button>
      )}
      <button className="tool-btn" title={maximized ? "还原窗口" : "最大化设定窗口"} onClick={onToggleMax}>
        ⤢
      </button>
      <button className="tool-btn" title="关闭" onClick={onClose}>
        <IconClose size={14} />
      </button>
    </div>
  );
}
