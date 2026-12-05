import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import type { ContinueCandidate, ContinueIntent } from "@/api/types";
import { IconClose, IconMinus, IconPen, IconSparkle } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";

/**
 * 光标级定向续写悬浮面板（借鉴 AI-Novel + 马良创作交接）
 *
 * 入口：正文头「续写本章」按钮（权威规格 §8.1，位置不动）。
 * 面板：悬浮可拖动，不占正文区（正文是主角，无右栏）。
 * 交互：6 意图胶囊 → 生成 2-3 候选 → 人挑一个插入光标 → 人确认保存（T1：不自动落盘）。
 *
 * 实测马良续写形态（本地 bundle creativeHandoff-Csw5b9L4.js）：
 *   continue_scene / reuse_clue / opponent_move / write_chapter 四种交接任务 + 可拖动浮窗。
 * AI-Novel 真相核查：6 意图 + 2-3 候选 + 人工确认插入。两者融合。
 */

const INTENTS: { key: ContinueIntent; label: string; hint: string }[] = [
  { key: "continue", label: "继续", hint: "顺着当前场景往下推进" },
  { key: "transition", label: "过渡", hint: "场景/时间/视角的衔接" },
  { key: "dialogue", label: "对白", hint: "以人物对话推动" },
  { key: "description", label: "描写", hint: "环境/物件/身体感知细节" },
  { key: "inner_thought", label: "内心", hint: "判断、盘算与认知翻层" },
  { key: "conflict", label: "冲突", hint: "引入对抗、阻力与危机感" },
];

export function ContinuePanel({
  bookId,
  chapter,
  text,
  cursor,
  onInsert,
  onClose,
}: {
  bookId: string;
  chapter: number;
  /** 当前正文全文 */
  text: string;
  /** 打开面板时光标在 textarea 中的位置 */
  cursor: number;
  /** 人挑中候选后，把 (位置, 文本) 交回工作台插入（不落盘） */
  onInsert: (pos: number, content: string) => void;
  onClose: () => void;
}) {
  const [intent, setIntent] = useState<ContinueIntent>("continue");
  const [instruction, setInstruction] = useState("");
  const [pos, setPos] = useState(cursor); // 插入位置（可在面板里微调）
  const [candidates, setCandidates] = useState<ContinueCandidate[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  const [runSeq, setRunSeq] = useState(0);
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState("");
  const [collapsed, setCollapsed] = useState(false);

  // 拖动（复用设定卡形态）
  const [origin, setOrigin] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  useEffect(() => {
    const w = 760;
    setOrigin({ x: Math.max(20, (window.innerWidth - w) / 2 - 40), y: 70 });
  }, []);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!drag.current) return;
      setOrigin({ x: e.clientX - drag.current.dx, y: e.clientY - drag.current.dy });
    };
    const up = () => {
      drag.current = null;
      document.body.style.cursor = "";
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
  }, []);

  // before/after 由 pos 实时切分（pos 是字符偏移）
  const before = text.slice(0, pos);
  const after = text.slice(pos);

  async function generate() {
    setRunning(true);
    setErr("");
    setCandidates([]);
    setPicked(null);
    try {
      const r = await api.continueAtCursor(bookId, chapter, {
        intent,
        cursor: pos,
        before,
        after,
        count: 3,
        instruction,
      });
      if (!r.ok || !r.candidates?.length) {
        setErr(r.error || "生成失败，请重试");
        return;
      }
      setCandidates(r.candidates);
      setPicked(r.candidates[0]?.id ?? null);
      setRunSeq((v) => v + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "生成异常");
    } finally {
      setRunning(false);
    }
  }

  function insertPicked() {
    const c = candidates.find((x) => x.id === picked);
    if (!c) return;
    onInsert(pos, c.content);
  }

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="asset-collapsed"
        style={{ left: origin.x, top: origin.y }}
        title="点击展开定向续写"
      >
        <IconPen size={13} />
        <span className="truncate">定向续写 · 第 {chapter} 章</span>
        <span className="asset-collapsed-hint">续写</span>
      </button>
    );
  }

  return (
    <div
      className="dlg fixed flex flex-col overflow-hidden"
      style={{
        left: Math.min(origin.x, Math.max(12, window.innerWidth - Math.min(760, window.innerWidth - 24) - 12)),
        top: origin.y,
        width: "min(760px, calc(100vw - 24px))",
        maxHeight: "88dvh",
        zIndex: 60,
      }}
    >
      {/* 顶栏（拖动区） */}
      <EscToClose onClose={onClose} />
      <div
        className="dlg-head shrink-0"
        style={{ cursor: "grab" }}
        onMouseDown={(e) => {
          drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y };
          document.body.style.cursor = "grabbing";
        }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <IconSparkle size={15} />
        <span className="dlg-title">
          定向续写 · 第 {chapter} 章
        </span>
        <span className="dlg-sub">拖动 · 双击收起</span>
        <div className="asset-win-btns">
          <button className="tool-btn" title="最小化" onClick={() => setCollapsed(true)}>
            <IconMinus size={14} />
          </button>
          <button className="tool-btn" title="关闭" onClick={onClose}>
            <IconClose size={14} />
          </button>
        </div>
      </div>

      {/* 正文（唯一滚动区） */}
      <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
        {/* 意图胶囊 */}
        <div className="field-label">续写意图</div>
        <div className="mb-3 flex flex-wrap gap-1.5">
          {INTENTS.map((it) => (
            <button
              key={it.key}
              onClick={() => setIntent(it.key)}
              title={it.hint}
              className={"chip" + (intent === it.key ? " is-on" : "")}
              aria-pressed={intent === it.key}
            >
              {it.label}
            </button>
          ))}
        </div>

        {/* 插入位置微调 + 补充要求 */}
        <div className="mb-3 flex items-center gap-2 text-xs text-ink-2">
          <label className="shrink-0">
            插入位置（字符）
            <input
              type="number"
              min={0}
              max={text.length}
              value={pos}
              onChange={(e) => setPos(Math.max(0, Math.min(text.length, Number(e.target.value) || 0)))}
              className="field-xs ml-1 w-20"
            />
          </label>
          <span className="dlg-sub">正文共 {text.length} 字 · 前 {before.length} / 后 {after.length}</span>
        </div>
        <input
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="补充要求（可选，如：让顾阿绫插一句，压住沈砚的得意）"
          className="field mb-3"
        />

        <button
          onClick={() => void generate()}
          disabled={running}
          className="btn-primary mb-3"
        >
          <IconSparkle size={13} />
          {running
            ? "生成中…"
            : candidates.length > 0
              ? `再生成一批候选（已得 ${candidates.length} 个）`
              : `生成 ${INTENTS.find((i) => i.key === intent)?.label} 候选（1-3 个）`}
        </button>

        {err && <div className="mb-3 rounded bg-danger/10 px-2.5 py-1.5 text-xs text-danger">{err}</div>}

        {/* 候选卡 */}
        {candidates.length > 0 && (
          <div className="space-y-2">
            <div className="text-xs text-ink-3">候选（人挑一个，确认后插入正文；未保存前不算落盘）</div>
            {candidates.map((c, i) => (
              <label
                key={`${runSeq}-${c.id}`}
                className={"cand-card" + (picked === c.id ? " is-on" : "")}
                style={{ "--i": i } as CSSProperties}
              >
                <div className="mb-1.5 flex items-center gap-2">
                  <input
                    type="radio"
                    name="continue-cand"
                    checked={picked === c.id}
                    onChange={() => setPicked(c.id)}
                  />
                  <span className="text-xs font-medium text-ink">{c.label}</span>
                </div>
                <div className="whitespace-pre-wrap font-serif text-[13px] leading-relaxed text-ink">{c.content}</div>
                {c.rationale && <div className="mt-1.5 text-2xs text-ink-3">取向：{c.rationale}</div>}
                {c.risk && c.risk !== "无" && <div className="text-2xs text-danger">偏差：{c.risk}</div>}
              </label>
            ))}
          </div>
        )}
      </div>

      {/* 底部操作条 */}
      <div
        className="dlg-foot"
      >
        <span className="dlg-foot-note">插入只改编辑区，仍需手动保存</span>
        <button className="btn-ghost" onClick={onClose}>
          取消
        </button>
        <button
          onClick={insertPicked}
          disabled={!picked || candidates.length === 0}
          className="btn-primary"
          title="插入正文（仍需手动保存才会落盘）"
        >
          插入选中到正文
        </button>
      </div>
    </div>
  );
}
