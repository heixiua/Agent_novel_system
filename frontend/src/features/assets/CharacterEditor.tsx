import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import { IconDoc } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";
import { toggleWithViewTransition } from "@/components/ui/viewTransition";
import { CardFootActions, CardToolbar, CardWindowButtons } from "./CardToolbar";

/**
 * 角色专用悬浮卡（照旧稿「新建角色」弹窗实测 2026-12-01）
 *
 * 实测字段（browser_snapshot 真源）：
 *   `角色定位` combobox / `一两句话的简短总结` / `容貌、穿着、气质` / `身世、经历` /
 *   `对 AI 隐藏` / `按卷渐进开放` / 操作行 `角色卡怎么填·交给助手·AI智能补全·立绘·删除·取消·保存更改`
 * 权威规格 §4.3 补充多值字段：性格/目标/内在冲突/隐藏秘密/弱点（多）+ 核心属性（年龄/性别）。
 *
 * 数据策略（零覆写风险）：canon/characters.json 是共享真源（一文件22人），
 * 专有字段存进 asset.text 结构化段；AI 可见性走 DB 字段（updateAsset 不碰文件）。
 * 已有角色若来自共享文件（readonly），详述只读、只改 summary/AI可见性。
 */
const ROLES = ["主角", "配角", "反派", "路人", "龙套", "对手", "同伴", "盟友", "导师", "功能性角色"];
const MULTI_FIELDS = ["性格", "目标", "内在冲突", "隐藏秘密", "弱点"] as const;
type MultiKey = (typeof MULTI_FIELDS)[number];

export function CharacterEditor({
  bookId,
  asset,
  onClose,
  onSaved,
  onHandoff,
  onUpgrade,
}: {
  bookId: string;
  asset: { id: string; name: string; summary: string; hidden_from_ai: boolean; reveal_volume: number } | null;
  onClose: () => void;
  onSaved: () => void;
  /** 交给右侧会话（只填入，不自动发送） */
  onHandoff?: (text: string) => void;
  /** 付费门：打开订阅入口 */
  onUpgrade?: () => void;
}) {
  const [name, setName] = useState(asset?.name ?? "");
  const [role, setRole] = useState("配角");
  const [brief, setBrief] = useState("");
  const [appearance, setAppearance] = useState("");
  const [background, setBackground] = useState("");
  const [voice, setVoice] = useState("");
  const [syntaxBan, setSyntaxBan] = useState("");
  const [multi, setMulti] = useState<Record<MultiKey, string[]>>({
    性格: [""], 目标: [""], 内在冲突: [""], 隐藏秘密: [""], 弱点: [""],
  });
  const [age, setAge] = useState("");
  const [gender, setGender] = useState("");
  const [hidden, setHidden] = useState(asset?.hidden_from_ai ?? false);
  const [reveal, setReveal] = useState(asset?.reveal_volume ?? 0);
  const [readonly, setReadonly] = useState(false);
  const [saving, setSaving] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const [origin, setOrigin] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setOrigin({ x: Math.max(20, (window.innerWidth - 680) / 2), y: 70 });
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

  useEffect(() => {
    if (!asset) return;
    let alive = true;
    (async () => {
      try {
        const r = await api.readAsset(bookId, asset.id);
        if (!alive) return;
        setName(r.asset.name);
        setHidden(r.asset.hidden_from_ai);
        setReveal(r.asset.reveal_volume);
        const ro = (r as { readonly?: boolean }).readonly === true;
        setReadonly(ro);
        if (!ro && r.text) parseStructured(r.text);
      } catch { /* 忽略 */ }
    })();
    return () => { alive = false; };
  }, [bookId, asset]);

  function parseStructured(text: string) {
    const grab = (label: string): string => {
      const m = text.match(new RegExp(`##[ \\t]*${label}[ \\t]*\\r?\\n([\\s\\S]*?)(?=\\r?\\n##[ \\t]|$)`));
      return m ? m[1].trim() : "";
    };
    const roleV = grab("角色定位");
    if (ROLES.includes(roleV)) setRole(roleV);
    setBrief(grab("简要描述"));
    setAppearance(grab("外貌"));
    setBackground(grab("身世经历"));
    setVoice(grab("说话规则"));
    setSyntaxBan(grab("禁句"));
    for (const k of MULTI_FIELDS) {
      const lines = grab(k).split("\n").map((s) => s.replace(/^[-*]\s*/, "").trim()).filter(Boolean);
      if (lines.length) setMulti((m) => ({ ...m, [k]: lines }));
    }
    const props = grab("核心属性");
    const am = props.match(/年龄[:：]\s*(\S+)/); if (am) setAge(am[1]);
    const gm = props.match(/性别[:：]\s*(\S+)/); if (gm) setGender(gm[1]);
  }

  function structuredText(): string {
    const lines = [
      `# ${name.trim()}`, "",
      "## 角色定位", role, "",
      "## 简要描述", brief, "",
      "## 外貌", appearance, "",
      "## 身世经历", background, "",
      "## 说话规则", voice, "",
      "## 禁句", syntaxBan, "",
    ];
    for (const k of MULTI_FIELDS) {
      lines.push(`## ${k}`, ...multi[k].filter((s) => s.trim()).map((s) => `- ${s.trim()}`), "");
    }
    lines.push("## 核心属性", `年龄：${age || "未定"}`, `性别：${gender || "未定"}`, "");
    return lines.join("\n");
  }

  function setMultiItem(k: MultiKey, i: number, v: string) {
    setMulti((m) => ({ ...m, [k]: m[k].map((x, j) => (j === i ? v : x)) }));
  }

  async function aiComplete(instruction: string) {
    if (!name.trim()) {
      setErr("先填角色名，AI 才知道补谁");
      return;
    }
    setAiBusy(true);
    setErr("");
    setMsg("");
    try {
      const base =
        `名称：${name}\n定位：${role}\n` +
        `已有信息（既定资料，不要改动，只补充空缺）：\n` +
        `简述：${brief || "（暂无）"}\n外貌：${appearance || "（暂无）"}\n身世经历：${background || "（暂无）"}`;
      const r = await api.aiTextTask(
        bookId,
        "custom",
        base,
        "你是小说人物编辑。请根据以下需求补全这个角色的信息。\n" +
          `用户需求：${instruction}\n` +
          "要求：200–400 字，具体、有细节、能直接用于写作；不要罗列形容词；只输出正文，不要标题、不要解释。",
      );
      const out = (r.text || "").trim();
      if (!out) {
        setErr("AI 返回为空，稍后再试");
      } else {
        setBackground((b) => (b.trim() ? b.trimEnd() + "\n\n" + out : out));
        setMsg("AI 已补全到「身世经历」，确认后点保存更改");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "AI 补全失败");
    } finally {
      setAiBusy(false);
    }
  }

  async function save() {
    if (!name.trim()) { setErr("角色名不能为空"); return; }
    setSaving(true); setMsg(""); setErr("");
    try {
      const payload = {
        name: name.trim(),
        summary: brief || `${role} · ${age || "年龄未定"}${gender ? " · " + gender : ""}`,
        hidden_from_ai: hidden,
        reveal_volume: reveal,
        ...(readonly ? {} : { text: structuredText() }),
      };
      if (asset) {
        await api.updateAsset(bookId, asset.id, payload);
      } else {
        await api.createAsset(bookId, { kind: "character", name: name.trim(), summary: payload.summary, text: structuredText() });
      }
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
        title="点击展开角色卡"
      >
        <IconDoc size={13} />
        <span className="truncate">{name || "新角色"}</span>
        <span className="asset-collapsed-hint">角色</span>
      </button>
    );
  }

  return (
    <div
      ref={cardRef}
      className="dlg asset-card fixed flex flex-col overflow-hidden"
      style={{
        left: maximized ? 24 : origin.x, top: maximized ? 24 : origin.y,
        width: maximized ? "calc(100vw - 48px)" : `min(680px, calc(100vw - 32px))`,
        maxHeight: maximized ? "calc(100vh - 48px)" : `calc(100vh - ${origin.y}px - 16px)`,
        height: maximized ? "calc(100vh - 48px)" : undefined,
        zIndex: 60,
        viewTransitionName: `asset-character-${asset?.id ?? "new"}`,
      } as CSSProperties}
    >
      <EscToClose onClose={onClose} />
      <div
        className="dlg-head asset-card-head"
        onMouseDown={(e) => { drag.current = { dx: e.clientX - origin.x, dy: e.clientY - origin.y }; document.body.style.cursor = "grabbing"; }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <span className="dlg-title">
          {asset ? "编辑角色" : "新建角色"}
        </span>
        <span className="dlg-sub">拖动 · 双击收起</span>
        <CardWindowButtons
          maximized={maximized}
          onToggleMax={() => toggleWithViewTransition(() => setMaximized((v) => !v), cardRef.current)}
          onMinimize={() => setCollapsed(true)}
          onClose={onClose}
        />
      </div>

      <div className="dlg-toolbar">
        <CardToolbar
          helpLabel="角色卡怎么填"
          helpTitle="角色卡怎么填"
          helpLines={[
            "先定定位和名字，再补外貌、身世和性格多值项。稳定事实写进核心属性。",
            "多值项一行一条，AI 按条装配；写完一条按回车再加下一条。",
            "AI 只会补充当前卡片，完成后还需要你手动保存。",
          ]}
          handoffItems={[
            {
              label: "衍生相关角色",
              prompt: `我在写角色「${name || "未命名"}」（定位：${role}），请基于他/她衍生 3 个与之关系密切的角色，每个给名字、一句话关系、以及能制造冲突的点。`,
            },
            {
              label: "用规则生出剧情",
              prompt: `角色「${name || "未命名"}」设定如下：\n定位：${role}\n简述：${brief || "（暂无）"}\n外貌：${appearance || "（暂无）"}\n身世：${background || "（暂无）"}\n\n请用这个角色的动机与秘密推导 3 个剧情冲突，每个 2-3 句。`,
            },
            {
              label: "完善当前角色",
              prompt: `帮我完善角色「${name || "未命名"}」：\n${brief || "（暂无）"}\n${background || ""}`,
            },
            {
              label: "从公共库找参考",
              prompt: `我想给角色「${name || "未命名"}」找参考。先问我这个角色要承担什么功能，再给 3 个同类作品里的经典写法。`,
            },
            {
              label: "保存当前材料为文档",
              prompt: `把下面这段角色材料整理成结构清晰的文档：\n${brief || ""}\n${background || ""}`,
            },
          ]}
          onHandoff={onHandoff}
          aiTitle="AI 智能补全角色"
          aiHint="输入补全要求，按 Enter 生成；结果填进「身世经历」，不会自动保存。"
          onAi={aiComplete}
          aiBusy={aiBusy}
          imageLabel="立绘"
          gateText="立绘生成与图片管理仅订阅用户可使用。"
          onUpgrade={onUpgrade}
          onClose={onClose}
          onSave={() => void save()}
          saving={saving}
        />
      </div>

      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}
      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}
      {readonly && (
        <p className="px-4 pt-2 text-2xs text-ink-3">
          该角色来自共享 characters.json（一文件22人），专有字段只读；可改简述与 AI 可见性。
        </p>
      )}

      <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
        <input value={name} onChange={(e) => setName(e.target.value)}
          placeholder="角色名"
          className="asset-name-input mb-3" />

        <div className="mb-4">
          <label className="field-label">角色定位</label>
          <select value={role} onChange={(e) => setRole(e.target.value)} disabled={readonly}
            className="field w-auto">
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </div>

        <div className="mb-4">
          <label className="field-label">简要描述</label>
          <input value={brief} onChange={(e) => setBrief(e.target.value)} disabled={readonly}
            placeholder="一两句话的简短总结..."
            className="field" />
        </div>

        <div className="mb-4">
          <label className="field-label">外貌</label>
          <textarea value={appearance} onChange={(e) => setAppearance(e.target.value)} disabled={readonly}
            placeholder="容貌、穿着、气质..."
            className="field min-h-[74px] resize-y leading-relaxed" />
        </div>

        <div className="mb-4">
          <label className="field-label">身世经历</label>
          <textarea value={background} onChange={(e) => setBackground(e.target.value)} disabled={readonly}
            placeholder="身世、经历..."
            className="field min-h-[74px] resize-y leading-relaxed" />
        </div>

        <div className="mb-4">
          <label className="field-label">说话规则（声纹）</label>
          <textarea value={voice} onChange={(e) => setVoice(e.target.value)} disabled={readonly}
            placeholder="句子长短、口头禅、绝不会说的话..."
            className="field min-h-[64px] resize-y leading-relaxed" />
        </div>

        <div className="mb-4">
          <label className="field-label">禁句 / 硬约束</label>
          <textarea value={syntaxBan} onChange={(e) => setSyntaxBan(e.target.value)} disabled={readonly}
            placeholder="例如：绝不连续说三句以上陈述；绝不说脏字..."
            className="field min-h-[54px] resize-y leading-relaxed" />
        </div>

        {MULTI_FIELDS.map((k) => (
          <div key={k} className="mb-4">
            <div className="mb-1 flex items-center gap-2">
              <label className="text-xs font-medium text-ink">{k}</label>
              <button disabled={readonly} onClick={() => setMulti((m) => ({ ...m, [k]: [...m[k], ""] }))}
                className="chip-add disabled:opacity-40">
                + 新增
              </button>
            </div>
            {multi[k].map((v, i) => (
              <input key={i} value={v} onChange={(e) => setMultiItem(k, i, e.target.value)} disabled={readonly}
                placeholder={`${k}${i + 1}`}
                className="field mb-1" />
            ))}
          </div>
        ))}

        <div className="mb-4 grid grid-cols-2 gap-3">
          <div>
            <label className="field-label">年龄</label>
            <input value={age} onChange={(e) => setAge(e.target.value)} disabled={readonly}
              placeholder="未定" className="field" />
          </div>
          <div>
            <label className="field-label">性别</label>
            <input value={gender} onChange={(e) => setGender(e.target.value)} disabled={readonly}
              placeholder="未定" className="field" />
          </div>
        </div>

        <div className="mb-2 flex items-center gap-4">
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> 对 AI 隐藏
          </label>
          <label className="flex items-center gap-1.5 text-xs text-ink-2">
            按卷渐进开放
            <input type="number" min={0} value={reveal} onChange={(e) => setReveal(Number(e.target.value) || 0)}
              className="field w-16" />
          </label>
        </div>
      </div>

      <CardFootActions
        onClose={onClose}
        onSave={() => void save()}
        saving={saving}
        hint={readonly ? "只读字段来自共享 characters.json" : "保存后写回 canon 与索引"}
      />
    </div>
  );
}
