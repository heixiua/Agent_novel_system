import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import { IconDoc, IconSparkle } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";
import { toggleWithViewTransition } from "@/components/ui/viewTransition";
import { CardFootActions, CardWindowButtons } from "./CardToolbar";
import { suspenseStatus } from "./status";
import { CardToolbar } from "./CardToolbar";

/**
 * 悬念专用悬浮卡（照旧稿「新建悬念」弹窗实测 2026-12-01）
 *
 * 实测字段（browser_snapshot 真源）：
 *   `悬念阶段` combobox / `悬念强度` slider /
 *   `双击输入对悬念的详细描述、作用以及未来可能的展开方向...` /
 *   `埋设章节：选择章节` / `计划回收章节：暂未安排回收章节` /
 *   操作行 `悬念卡怎么填` `AI智能补全` `取消` `保存更改`
 *
 * 数据策略（T6 + 零覆写风险）：canon/foreshadow.json 是共享真源（一文件装22条），
 * 直接写会覆写整份 → 本卡把字段存进 asset.text 的结构化段，不碰共享 json。
 * 字段语义与 foreshadow.json 对齐（status/planted_chapter/planned_recover_chapter）。
 */
const STAGES = ["已规划", "未埋", "已埋", "已回收", "已超期", "贯穿物"];

export function SuspenseEditor({
  bookId,
  asset,
  onClose,
  onSaved,
  onHandoff,
  onUpgrade,
}: {
  bookId: string;
  /** null=新建 */
  asset: { id: string; name: string; summary: string } | null;
  onClose: () => void;
  onSaved: () => void;
  /** 交给右侧会话（只填入，不自动发送） */
  onHandoff?: (text: string) => void;
  /** 付费门：打开订阅入口 */
  onUpgrade?: () => void;
}) {
  const [name, setName] = useState(asset?.name ?? "");
  const [stage, setStage] = useState("已规划");
  const [intensity, setIntensity] = useState(3);
  const [detail, setDetail] = useState("");
  const [planted, setPlanted] = useState("");
  const [recover, setRecover] = useState("");
  const [saving, setSaving] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const status = suspenseStatus(asset?.summary);

  const [origin, setOrigin] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const w = 680;
    setOrigin({ x: Math.max(20, (window.innerWidth - w) / 2 - 30), y: 80 });
  }, []);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!drag.current) return;
      setOrigin({ x: e.clientX - drag.current.dx, y: e.clientY - drag.current.dy });
    };
    const up = () => { drag.current = null; document.body.style.cursor = ""; };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, []);

  // 已有悬念 → 从 text 结构化段回填
  useEffect(() => {
    if (!asset) return;
    let alive = true;
    (async () => {
      try {
        const r = await api.readAsset(bookId, asset.id);
        if (!alive) return;
        setName(r.asset.name);
        setSummaryFromAsset(r.asset.summary);
        parseStructured(r.text);
      } catch { /* 忽略 */ }
    })();
    return () => { alive = false; };
  }, [bookId, asset]);

  function setSummaryFromAsset(s: string) {
    // summary 里若含结构化标记，拆回字段（兼容旧数据）
    const m = s.match(/阶段[:：]\s*(\S+)/);
    if (m && STAGES.includes(m[1])) setStage(m[1]);
  }

  function parseStructured(text: string) {
    const grab = (label: string): string => {
      const m = text.match(new RegExp(`##\\s*${label}\\s*\\n([\\s\\S]*?)(?=\\n##\\s|$)`, "m"));
      return m ? m[1].trim() : "";
    };
    const stageV = grab("悬念阶段");
    if (STAGES.includes(stageV)) setStage(stageV);
    const intV = parseInt(grab("悬念强度") || "3", 10);
    if (!Number.isNaN(intV)) setIntensity(Math.max(1, Math.min(5, intV)));
    setDetail(grab("悬念详述"));
    setPlanted(grab("埋设章节").replace(/[^\d]/g, ""));
    setRecover(grab("计划回收章节").replace(/[^\d]/g, ""));
  }

  function structuredText(): string {
    return [
      `# ${name.trim()}`,
      "",
      "## 悬念阶段",
      stage,
      "",
      "## 悬念强度",
      String(intensity),
      "",
      "## 悬念详述",
      detail,
      "",
      "## 埋设章节",
      planted || "未安排",
      "",
      "## 计划回收章节",
      recover || "暂未安排回收章节",
    ].join("\n");
  }

  async function aiComplete(instruction: string) {
    if (!name.trim()) {
      setErr("先填悬念名，AI 才知道补什么");
      return;
    }
    setAiBusy(true);
    setErr("");
    setMsg("");
    try {
      const base =
        `名称：${name}\n阶段：${stage}\n强度：${intensity}/5\n` +
        `已有信息（既定资料，不要改动，只补充空缺）：\n${detail || "（暂无）"}`;
      const r = await api.aiTextTask(
        bookId,
        "custom",
        base,
        "你是小说结构编辑。请根据以下需求补全这个悬念的说明。\n" +
          `用户需求：${instruction}\n` +
          "要求：写清读者要等的那个问题、它如何被不断提起、以及回收时的代价；200–400 字；只输出正文。",
      );
      const out = (r.text || "").trim();
      if (!out) {
        setErr("AI 返回为空，稍后再试");
      } else {
        setDetail((d) => (d.trim() ? d.trimEnd() + "\n\n" + out : out));
        setMsg("AI 已补全到「悬念详述」，确认后点保存更改");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "AI 补全失败");
    } finally {
      setAiBusy(false);
    }
  }

  async function save() {
    if (!name.trim()) { setErr("悬念名不能为空"); return; }
    setSaving(true); setMsg(""); setErr("");
    try {
      const payload = {
        name: name.trim(),
        summary: `阶段：${stage} · 强度：${intensity}/5 · 埋第${planted || "?"}章 / 计划回收第${recover || "?"}章`,
        text: structuredText(),
      };
      if (asset) await api.updateAsset(bookId, asset.id, payload);
      else await api.createAsset(bookId, { kind: "suspense", ...payload });
      setMsg("已保存");
      onSaved();
      setTimeout(onClose, 500);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally { setSaving(false); }
  }

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="asset-collapsed"
        style={{ left: origin.x, top: origin.y }}
        title="点击展开悬念卡"
      >
        <IconDoc size={13} />
        <span className="truncate">{name || "新悬念"}</span>
        <span className="asset-collapsed-hint">悬念</span>
      </button>
    );
  }

  return (
    <div
      ref={cardRef}
      className="dlg asset-card fixed flex flex-col overflow-hidden"
      style={{
        left: maximized ? 24 : origin.x, top: maximized ? 24 : origin.y,
        width: maximized ? "calc(100vw - 48px)" : "min(680px, calc(100vw - 32px))",
        maxHeight: maximized ? "calc(100vh - 48px)" : `calc(100vh - ${origin.y}px - 16px)`,
        height: maximized ? "calc(100vh - 48px)" : undefined,
        zIndex: 60,
        viewTransitionName: `asset-suspense-${asset?.id ?? "new"}`,
      } as CSSProperties}
    >
      <EscToClose onClose={onClose} />
      {/* 顶栏（拖动区） */}
      <div
        className="dlg-head asset-card-head"
        onMouseDown={(e) => { drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y }; document.body.style.cursor = "grabbing"; }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <IconSparkle size={15} />
        <span className="dlg-title">
          {asset ? "编辑悬念" : "新建悬念"}
        </span>
        <span className="dlg-sub" title={status || undefined}>
          {status ? `${status} · ` : ""}拖动 · 双击收起
        </span>
        <CardWindowButtons
          maximized={maximized}
          onToggleMax={() => toggleWithViewTransition(() => setMaximized((v) => !v), cardRef.current)}
          onMinimize={() => setCollapsed(true)}
          onClose={onClose}
        />
      </div>

      {/* 操作行（照旧稿：悬念卡怎么填 / 交给助手 / AI智能补全 / 取消 / 保存更改） */}
      <div className="dlg-toolbar">
        <CardToolbar
          helpLabel="悬念卡怎么填"
          helpTitle="悬念卡怎么填"
          helpLines={[
            "先写清读者要等的那个问题（一句话说得出），再定阶段和强度。",
            "埋设章节记它第一次出现的位置；计划回收章节可以先空着，但空白久了要补。",
            "AI 只会补充当前卡片，完成后还需要你手动保存。",
          ]}
          handoffItems={[
            {
              label: "衍生相关悬念",
              prompt: `我在写悬念「${name || "未命名"}」（阶段：${stage}，强度：${intensity}），请基于它衍生 3 个可交织的次悬念，每个给一句问题、埋设时机、回收条件。`,
            },
            {
              label: "用规则生出剧情",
              prompt: `悬念「${name || "未命名"}」如下：\n${detail || "（暂无）"}\n\n请推导 3 种回收方式，每种说明代价与后果，各 2-3 句。`,
            },
            {
              label: "完善当前悬念",
              prompt: `帮我完善悬念「${name || "未命名"}」：\n${detail || "（暂无）"}`,
            },
            {
              label: "从公共库找参考",
              prompt: `我想给悬念「${name || "未命名"}」找参考。先问我这个悬念要吊读者多久，再给 3 个同类作品的经典处理。`,
            },
            {
              label: "保存当前材料为文档",
              prompt: `把下面这段悬念材料整理成结构清晰的文档：\n${detail || "（暂无）"}`,
            },
          ]}
          onHandoff={onHandoff}
          aiTitle="AI 智能补全悬念"
          aiHint="输入补全要求，按 Enter 生成；结果填进详情，不会自动保存。"
          onAi={aiComplete}
          aiBusy={aiBusy}
          imageLabel="插图"
          gateText="悬念插图与图片管理仅订阅用户可使用。"
          onUpgrade={onUpgrade}
          onClose={onClose}
          onSave={() => void save()}
          saving={saving}
        />
      </div>

      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}
      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}

      <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
        <input value={name} onChange={(e) => setName(e.target.value)}
          placeholder="悬念名"
          className="mb-4 w-full bg-transparent text-center text-xl font-semibold outline-none"
          style={{ color: "rgb(var(--ink))" }} />

        {/* 悬念阶段 combobox */}
        <div className="mb-4">
          <label className="field-label">悬念阶段</label>
          <select value={stage} onChange={(e) => setStage(e.target.value)}
            className="field w-auto">
            {STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>

        {/* 悬念强度 slider */}
        <div className="mb-4">
          <label className="field-label">
            悬念强度 <span className="text-ink-3">{intensity}/5</span>
          </label>
          <input type="range" min={1} max={5} step={1} value={intensity}
            onChange={(e) => setIntensity(Number(e.target.value))}
            className="w-full max-w-xs accent-[rgb(var(--accent))]" />
          <div className="flex max-w-xs justify-between text-2xs text-ink-3">
            <span>弱</span><span>中</span><span>强</span>
          </div>
        </div>

        {/* 悬念详述 */}
        <div className="mb-4">
          <label className="field-label">悬念详述</label>
          <textarea value={detail} onChange={(e) => setDetail(e.target.value)}
            placeholder="双击输入对悬念的详细描述、作用以及未来可能的展开方向..."
            className="field min-h-[140px] resize-y leading-relaxed" />
        </div>

        {/* 埋设 / 计划回收章节 */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="field-label">埋设章节</label>
            <input type="number" min={1} value={planted} onChange={(e) => setPlanted(e.target.value)}
              placeholder="选择章节"
              className="field" />
          </div>
          <div>
            <label className="field-label">计划回收章节</label>
            <input type="number" min={1} value={recover} onChange={(e) => setRecover(e.target.value)}
              placeholder="暂未安排回收章节"
              className="field" />
          </div>
        </div>
      </div>

      <CardFootActions
        onClose={onClose}
        onSave={() => void save()}
        saving={saving}
        hint="保存后写回 canon 与索引"
      />
    </div>
  );
}
