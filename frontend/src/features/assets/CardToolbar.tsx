import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { IconClose, IconGear, IconMaximize, IconMinus, IconRestore, IconSparkle } from "@/components/icons";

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
 * 视觉一律走 .card-pop / .card-pop-* 语法，不在 JSX 里写死颜色。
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

  // 小窗自己吃 Esc：先关小窗，再让外层卡片关
  useEffect(() => {
    if (!pop) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPop(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pop]);

  function openAt(e: React.MouseEvent, type: "help" | "handoff" | "ai" | "gate") {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setPop({ type, x: r.left, y: r.bottom + 6 });
  }

  async function runAi() {
    if (!aiInput.trim() || aiBusy) return;
    await onAi(aiInput.trim());
    setAiInput("");
    setPop(null);
  }

  const popStyle = (w: number): React.CSSProperties => ({
    left: pop?.x ?? 0,
    top: pop?.y ?? 0,
    width: w,
  });

  return (
    <div className="dlg-toolbar-main">
      <button
        onClick={(e) => openAt(e, "help")}
        title={helpTitle}
        className={"act-btn" + (helpLabel.length <= 2 ? " act-btn-round" : "")}
      >
        {helpLabel}
      </button>
      <button
        onClick={(e) => openAt(e, "handoff")}
        disabled={!onHandoff}
        title={onHandoff ? "把当前卡片交给右侧 AI 会话继续写" : "右侧会话不可用"}
        className="act-btn"
      >
        <IconGear size={12} />
        交给助手
      </button>
      <button
        onClick={(e) => openAt(e, "ai")}
        disabled={aiBusy || saving}
        className="act-btn"
      >
        <IconSparkle size={12} />
        {aiBusy ? "补全中…" : "AI 智能补全"}
      </button>
      <button
        onClick={(e) => openAt(e, "gate")}
        title={`${imageLabel}（订阅功能）`}
        className="act-btn"
      >
        {imageLabel}
      </button>
      <span className="act-busy">{saving ? "保存中…" : ""}</span>

      {pop && createPortal(
        <>
          <div className="card-pop-veil" onClick={() => setPop(null)} />
          {pop.type === "help" && (
            <div style={popStyle(288)} className="card-pop">
              <p className="card-pop-title">{helpTitle}</p>
              {helpLines.map((l) => (
                <p key={l} className="card-pop-line">{l}</p>
              ))}
              {helpMore && (
                <div className="card-pop-well">
                  名称与类型决定它属于哪一类；简述是装配给 AI 的那一两句；详述放长篇背景。
                  别名用于正文里换称呼时仍能对上；核心属性放稳定事实（年龄/势力/距离）；
                  不确定的、可能随剧情变化的，写在详述里，不要写成属性。
                </div>
              )}
              <div className="card-pop-foot">
                <button className="link-btn" onClick={() => setHelpMore((v) => !v)}>
                  {helpMore ? "收起字段说明" : "查看字段说明"}
                </button>
                <button className="link-btn link-btn-mute" onClick={() => setPop(null)}>
                  知道了
                </button>
              </div>
            </div>
          )}

          {pop.type === "handoff" && (
            <div style={popStyle(242)} className="card-pop card-pop-menu">
              {handoffItems.map((it) => (
                <button
                  key={it.label}
                  onClick={() => {
                    onHandoff?.(it.prompt);
                    setPop(null);
                  }}
                  className="card-pop-item"
                >
                  {it.label}
                </button>
              ))}
              <p className="card-pop-note">选择后先填入右侧助手，检查后再发送。</p>
            </div>
          )}

          {pop.type === "ai" && (
            <div style={popStyle(320)} className="card-pop">
              <p className="card-pop-title">{aiTitle}</p>
              <p className="card-pop-line">{aiHint}</p>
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
                className="field field-xs"
              />
              <div className="card-pop-foot">
                <span className="card-pop-model">{aiModel || "默认模型"}</span>
                <button
                  onClick={() => void runAi()}
                  disabled={!aiInput.trim() || aiBusy}
                  className="btn-primary btn-sm"
                >
                  {aiBusy ? "生成中…" : "生成"}
                </button>
              </div>
            </div>
          )}

          {pop.type === "gate" && (
            <div style={popStyle(300)} className="card-pop">
              <p className="card-pop-line">{gateText}</p>
              <div className="card-pop-foot">
                <button
                  onClick={() => {
                    setPop(null);
                    onUpgrade?.();
                  }}
                  disabled={!onUpgrade}
                  title={onUpgrade ? "打开订阅入口" : "当前部署未配置订阅"}
                  className="btn-primary btn-sm"
                >
                  立即升级订阅
                </button>
                <button onClick={() => setPop(null)} className="link-btn link-btn-mute">
                  知道了
                </button>
              </div>
            </div>
          )}
        </>,
        document.body,
      )}
    </div>
  );
}

/** 卡片底部动作：取消 / 保存（从操作行拆出来，三张卡统一走 dlg-foot） */
export function CardFootActions({
  onClose,
  onSave,
  saving,
  saveLabel = "保存更改",
  hint,
}: {
  onClose: () => void;
  onSave: () => void;
  saving: boolean;
  saveLabel?: string;
  hint?: string;
}) {
  return (
    <div className="dlg-foot">
      {hint && <span className="dlg-foot-note">{hint}</span>}
      <button onClick={onClose} className="btn-ghost">
        取消
      </button>
      <button onClick={onSave} disabled={saving} className="btn-primary">
        {saving ? "保存中…" : saveLabel}
      </button>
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
    <div className="asset-win-btns" onMouseDown={(e) => e.stopPropagation()}>
      {onMinimize && (
        <button className="tool-btn" title="最小化（收起成小条）" onClick={onMinimize}>
          <IconMinus size={14} />
        </button>
      )}
      <button
        className="tool-btn"
        title={maximized ? "还原窗口" : "最大化设定窗口"}
        onClick={onToggleMax}
      >
        {maximized ? <IconRestore size={14} /> : <IconMaximize size={14} />}
      </button>
      <button className="tool-btn" title="关闭（Esc）" onClick={onClose}>
        <IconClose size={14} />
      </button>
    </div>
  );
}
