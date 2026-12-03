import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import type { ContinueCandidate, ContinueIntent } from "@/api/types";
import { IconClose, IconSparkle } from "@/components/icons";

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
        className="fixed rounded-md px-3 py-2 text-xs"
        style={{
          left: origin.x,
          top: origin.y,
          background: "rgb(255 254 252)",
          border: "1px solid rgba(51,52,56,.14)",
          boxShadow: "0 8px 24px rgba(51,52,56,.13)",
          color: "rgb(51 52 56)",
          zIndex: 60,
        }}
      >
        ✎ 定向续写（点击展开）
      </button>
    );
  }

  return (
    <div
      className="fixed flex flex-col overflow-hidden"
      style={{
        left: Math.min(origin.x, Math.max(12, window.innerWidth - Math.min(760, window.innerWidth - 24) - 12)),
        top: origin.y,
        width: "min(760px, calc(100vw - 24px))",
        maxHeight: "88dvh",
        background: "rgb(255 254 252)",
        borderRadius: 12,
        border: "1px solid rgba(51,52,56,.14)",
        boxShadow: "0 16px 48px rgba(51,52,56,.18)",
        zIndex: 60,
      }}
    >
      {/* 顶栏（拖动区） */}
      <div
        className="flex shrink-0 items-center gap-2 px-4 py-2.5"
        style={{ borderBottom: "1px solid rgb(238 236 230)", cursor: "grab" }}
        onMouseDown={(e) => {
          drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y };
          document.body.style.cursor = "grabbing";
        }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <IconSparkle size={15} />
        <span className="text-[15px] font-medium" style={{ color: "rgb(51 52 56)" }}>
          定向续写 · 第 {chapter} 章
        </span>
        <span className="text-2xs text-ink-3">拖动 · 双击收起</span>
        <div className="ml-auto flex items-center gap-1">
          <button className="tool-btn" title="最小化" onClick={() => setCollapsed(true)}>
            －
          </button>
          <button className="tool-btn" title="关闭" onClick={onClose}>
            <IconClose size={14} />
          </button>
        </div>
      </div>

      {/* 正文（唯一滚动区） */}
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {/* 意图胶囊 */}
        <div className="mb-1 text-xs font-medium text-ink">续写意图</div>
        <div className="mb-3 flex flex-wrap gap-1.5">
          {INTENTS.map((it) => (
            <button
              key={it.key}
              onClick={() => setIntent(it.key)}
              title={it.hint}
              className="rounded-full px-3 py-1 text-xs transition-colors"
              style={
                intent === it.key
                  ? { background: "rgb(220 232 224)", color: "rgb(52 84 71)", fontWeight: 600 }
                  : { background: "rgb(244 243 239)", color: "rgb(92 93 97)" }
              }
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
              className="ml-1 w-20 rounded border border-line bg-transparent px-1.5 py-0.5 text-ink"
            />
          </label>
          <span className="text-2xs text-ink-3">正文共 {text.length} 字 · 前 {before.length} / 后 {after.length}</span>
        </div>
        <input
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="补充要求（可选，如：让顾阿绫插一句，压住沈砚的得意）"
          className="mb-3 w-full rounded border border-line bg-transparent px-2.5 py-1.5 text-xs text-ink outline-none placeholder:text-ink-3"
        />

        <button
          onClick={() => void generate()}
          disabled={running}
          className="mb-3 flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          style={{ background: "rgb(52 84 71)" }}
        >
          <IconSparkle size={13} />
          {running ? "生成中…" : `生成 ${INTENTS.find((i) => i.key === intent)?.label} 候选（2-3 个）`}
        </button>

        {err && <div className="mb-3 rounded bg-danger/10 px-2.5 py-1.5 text-xs text-danger">{err}</div>}

        {/* 候选卡 */}
        {candidates.length > 0 && (
          <div className="space-y-2">
            <div className="text-xs text-ink-3">候选（人挑一个，确认后插入正文；未保存前不算落盘）</div>
            {candidates.map((c) => (
              <label
                key={c.id}
                className="block cursor-pointer rounded-md p-3"
                style={{
                  border: `1px solid ${picked === c.id ? "rgb(52 84 71)" : "rgba(51,52,56,.14)"}`,
                  background: picked === c.id ? "rgb(246 250 247)" : "rgb(252 251 247)",
                }}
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
        className="flex shrink-0 items-center justify-end gap-2 px-4 py-2.5"
        style={{ borderTop: "1px solid rgb(238 236 230)" }}
      >
        <button className="rounded px-3 py-1.5 text-xs text-ink-2 hover:bg-line/60" onClick={onClose}>
          取消
        </button>
        <button
          onClick={insertPicked}
          disabled={!picked || candidates.length === 0}
          className="rounded-md px-4 py-1.5 text-xs font-medium text-white disabled:opacity-40"
          style={{ background: "rgb(52 84 71)" }}
          title="插入正文（仍需手动保存才会落盘）"
        >
          插入选中到正文
        </button>
      </div>
    </div>
  );
}
