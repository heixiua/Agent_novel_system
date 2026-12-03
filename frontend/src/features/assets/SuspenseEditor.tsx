import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { IconClose, IconSparkle } from "@/components/icons";

/**
 * 悬念专用悬浮卡（照马良「新建悬念」弹窗实测 2026-12-01）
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
}: {
  bookId: string;
  /** null=新建 */
  asset: { id: string; name: string; summary: string } | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(asset?.name ?? "");
  const [stage, setStage] = useState("已规划");
  const [intensity, setIntensity] = useState(3);
  const [detail, setDetail] = useState("");
  const [planted, setPlanted] = useState("");
  const [recover, setRecover] = useState("");
  const [saving, setSaving] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const [origin, setOrigin] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  useEffect(() => {
    const w = 760;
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

  return (
    <div
      className="fixed flex flex-col overflow-hidden"
      style={{
        left: maximized ? 24 : origin.x, top: maximized ? 24 : origin.y,
        width: maximized ? "calc(100vw - 48px)" : 760,
        maxHeight: maximized ? "calc(100vh - 48px)" : "86vh",
        height: maximized ? "calc(100vh - 48px)" : undefined,
        background: "rgb(255 254 252)", borderRadius: 12,
        border: "1px solid rgba(51,52,56,.14)", boxShadow: "0 16px 48px rgba(51,52,56,.18)", zIndex: 60,
      }}
    >
      {/* 顶栏（拖动区） */}
      <div
        className="flex shrink-0 items-center gap-2 px-4 py-2.5"
        style={{ borderBottom: "1px solid rgb(238 236 230)", cursor: "grab" }}
        onMouseDown={(e) => { drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y }; document.body.style.cursor = "grabbing"; }}
      >
        <IconSparkle size={15} />
        <span className="text-[15px] font-medium" style={{ color: "rgb(51 52 56)" }}>
          {asset ? "编辑悬念" : "新建悬念"}
        </span>
        <span className="text-2xs text-ink-3">拖动 · 双击收起</span>
        <div className="ml-auto flex items-center gap-1">
          <button className="tool-btn" title={maximized ? "还原窗口" : "最大化设定窗口"} onClick={() => setMaximized((v) => !v)}>⤢</button>
          <button className="tool-btn" title="关闭" onClick={onClose}><IconClose size={14} /></button>
        </div>
      </div>

      {/* 操作行（照马良：悬念卡怎么填 / AI智能补全 / 取消 / 保存更改） */}
      <div className="flex shrink-0 items-center gap-2 px-4 py-2" style={{ borderBottom: "1px solid rgb(238 236 230)" }}>
        <button className="rounded px-2 py-1 text-2xs text-ink-3 hover:bg-line/50" title="悬念卡怎么填">悬念卡怎么填</button>
        <button className="flex items-center gap-1 rounded px-2 py-1 text-2xs text-ink-2 hover:bg-line/50">
          <IconSparkle size={11} /> AI智能补全
        </button>
        <div className="ml-auto flex items-center gap-1.5">
          <button onClick={onClose} className="rounded px-2 py-1 text-2xs text-ink-3 hover:bg-line/50">取消</button>
          <button onClick={() => void save()} disabled={saving}
            className="rounded px-3 py-1 text-2xs text-white disabled:opacity-40"
            style={{ background: "rgb(52 84 71)" }}>
            {saving ? "保存中" : "保存更改"}
          </button>
        </div>
      </div>

      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}
      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        <input value={name} onChange={(e) => setName(e.target.value)}
          placeholder="悬念名"
          className="mb-4 w-full bg-transparent text-center text-xl font-semibold outline-none"
          style={{ color: "rgb(51 52 56)" }} />

        {/* 悬念阶段 combobox */}
        <div className="mb-4">
          <label className="mb-1 block text-xs font-medium text-ink">悬念阶段</label>
          <select value={stage} onChange={(e) => setStage(e.target.value)}
            className="rounded-md border border-line bg-white px-2.5 py-1.5 text-xs text-ink">
            {STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>

        {/* 悬念强度 slider */}
        <div className="mb-4">
          <label className="mb-1 block text-xs font-medium text-ink">
            悬念强度 <span className="text-ink-3">{intensity}/5</span>
          </label>
          <input type="range" min={1} max={5} step={1} value={intensity}
            onChange={(e) => setIntensity(Number(e.target.value))}
            className="w-full max-w-xs accent-[#345447]" />
          <div className="flex max-w-xs justify-between text-2xs text-ink-3">
            <span>弱</span><span>中</span><span>强</span>
          </div>
        </div>

        {/* 悬念详述 */}
        <div className="mb-4">
          <label className="mb-1 block text-xs font-medium text-ink">悬念详述</label>
          <textarea value={detail} onChange={(e) => setDetail(e.target.value)}
            placeholder="双击输入对悬念的详细描述、作用以及未来可能的展开方向..."
            className="min-h-[140px] w-full resize-y rounded-md border border-line bg-white px-2.5 py-2 text-sm leading-relaxed text-ink outline-none placeholder:text-ink-3" />
        </div>

        {/* 埋设 / 计划回收章节 */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-ink">埋设章节</label>
            <input type="number" min={1} value={planted} onChange={(e) => setPlanted(e.target.value)}
              placeholder="选择章节"
              className="w-full rounded-md border border-line bg-white px-2.5 py-1.5 text-xs text-ink" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-ink">计划回收章节</label>
            <input type="number" min={1} value={recover} onChange={(e) => setRecover(e.target.value)}
              placeholder="暂未安排回收章节"
              className="w-full rounded-md border border-line bg-white px-2.5 py-1.5 text-xs text-ink" />
          </div>
        </div>
      </div>
    </div>
  );
}
