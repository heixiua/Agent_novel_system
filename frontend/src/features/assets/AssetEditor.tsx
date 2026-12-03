import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { IconClose, IconDoc, IconGear, IconSparkle } from "@/components/icons";
import { ASSET_KINDS } from "./assetTypes";

/**
 * 新设定 / 编辑设定 悬浮卡（照马良「新设定」弹窗实测 2026-11-30）
 *
 * 实测结构：
 *   顶栏：`新设定` + `拖动 · 双击收起` + [－][⤢][×]
 *   标签页行：`新设定` + `拖放设定到此处添加标签页`
 *   tab + 操作同行：`详情 / 关系` + `⊙交给助手 / AI智能补全 / 插图 / 取消 / 保存更改`
 *   主体：
 *     类型标签（角色 ⌄）
 *     大标题「新设定」（可编辑 = 设定名）
 *     `+别名`  `+标签`
 *     ❖ 设定详述（双击输入大段文本）
 *     ❖ 核心属性  `+新增属性`
 *     ❖ AI 可见性：对 AI 隐藏（开关）/ 按卷渐进开放（开关）
 *
 * 规格：760×774，可拖动，双击标题栏收起
 */
export function AssetEditor({
  bookId,
  asset,
  initialKind,
  onClose,
  onSaved,
}: {
  bookId: string;
  /** 传 null 表示新建 */
  asset: { id: string; kind: string; name: string; summary: string; hidden_from_ai: boolean; reveal_volume: number } | null;
  /** 新建时的默认类型（马良新建设定/新建角色菜单项区分） */
  initialKind?: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(asset?.name ?? "");
  const [kind, setKind] = useState(asset?.kind ?? initialKind ?? "setting");
  const [detail, setDetail] = useState("");
  const [summary, setSummary] = useState(asset?.summary ?? "");
  const [hidden, setHidden] = useState(asset?.hidden_from_ai ?? false);
  const [revealVol, setRevealVol] = useState(asset?.reveal_volume ?? 0);
  const [aliases, setAliases] = useState<string[]>([]);
  const [tags, setTags] = useState<string[]>([]);
  const [tab, setTab] = useState<"detail" | "relation">("detail");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  // 最大化（马良顶栏 ⤢：展开到近全屏，再点还原）
  const [maximized, setMaximized] = useState(false);
  // 共享 canon 文件（characters.json 等）→ 详述只读，避免覆写整份数据
  const [readonlyDetail, setReadonlyDetail] = useState(false);
  const [readonlyNote, setReadonlyNote] = useState("");

  // 拖动
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  // 初始居中
  useEffect(() => {
    const w = 760;
    setPos({ x: Math.max(20, (window.innerWidth - w) / 2), y: 90 });
  }, []);

  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!drag.current) return;
      setPos({ x: e.clientX - drag.current.dx, y: e.clientY - drag.current.dy });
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

  // 已有资产 → 载入全文
  useEffect(() => {
    if (!asset) return;
    let alive = true;
    (async () => {
      try {
        const r = await api.readAsset(bookId, asset.id);
        if (!alive) return;
        // 共享 canon 文件（一个文件装几十条）不返回全文，详述只读
        const ro = (r as { readonly?: boolean }).readonly === true;
        setReadonlyDetail(ro);
        setReadonlyNote((r as { note?: string }).note ?? "");
        setDetail(ro ? "" : r.text);
        setSummary(r.asset.summary);
        setHidden(r.asset.hidden_from_ai);
        setRevealVol(r.asset.reveal_volume);
      } catch {
        /* 忽略 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, asset]);

  async function save() {
    if (!name.trim()) {
      setErr("设定名不能为空");
      return;
    }
    setSaving(true);
    setMsg("");
    setErr("");
    try {
      if (asset) {
        await api.updateAsset(bookId, asset.id, {
          name: name.trim(),
          summary,
          ...(readonlyDetail ? {} : { text: detail }),
          hidden_from_ai: hidden,
          reveal_volume: revealVol,
        });
      } else {
        await api.createAsset(bookId, {
          kind,
          name: name.trim(),
          summary,
          text: detail || `# ${name.trim()}\n\n`,
        });
      }
      setMsg("已保存");
      onSaved();
      setTimeout(onClose, 600);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="fixed rounded-md px-3 py-1.5 text-xs"
        style={{
          left: pos.x,
          top: pos.y,
          background: "rgb(250,247,241)",
          border: "1px solid rgba(51,52,56,.14)",
          boxShadow: "0 8px 24px rgba(51,52,56,.13)",
          zIndex: 60,
        }}
      >
        📄 {name || "新设定"}（点击展开）
      </button>
    );
  }

  return (
    <div
      ref={cardRef}
      className="fixed flex flex-col overflow-hidden"
      style={{
        left: maximized ? 24 : pos.x,
        top: maximized ? 24 : pos.y,
        width: maximized ? "calc(100vw - 48px)" : 760,
        maxHeight: maximized ? "calc(100vh - 48px)" : 774,
        height: maximized ? "calc(100vh - 48px)" : undefined,
        background: "rgb(255 254 252)",
        borderRadius: 12,
        border: "1px solid rgba(51,52,56,0.14)",
        boxShadow: "0 16px 48px rgba(51,52,56,0.18)",
        zIndex: 60,
      }}
    >
      {/* 顶栏（拖动区） */}
      <div
        className="flex shrink-0 items-center gap-2 px-4 py-2.5"
        style={{ borderBottom: "1px solid rgb(238 236 230)", cursor: "grab" }}
        onMouseDown={(e) => {
          drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y };
          document.body.style.cursor = "grabbing";
        }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <span className="text-[15px] font-medium" style={{ color: "rgb(51 52 56)" }}>
          {asset ? "编辑设定" : "新设定"}
        </span>
        <span className="text-2xs text-ink-3">拖动 · 双击收起</span>
        <div className="ml-auto flex items-center gap-1">
          <button className="tool-btn" title="最小化" onClick={() => setCollapsed(true)}>
            －
          </button>
          <button
            className="tool-btn"
            title={maximized ? "还原窗口" : "最大化设定窗口"}
            onClick={() => setMaximized((v) => !v)}
          >
            ⤢
          </button>
          <button className="tool-btn" title="关闭" onClick={onClose}>
            <IconClose size={14} />
          </button>
        </div>
      </div>

      {/* 标签页行 */}
      <div className="flex shrink-0 items-center gap-2 px-4 py-1.5" style={{ background: "rgb(250 249 245)" }}>
        <span className="rounded px-2 py-0.5 text-2xs" style={{ background: "rgb(238 236 230)", color: "rgb(51 52 56)" }}>
          {name || "新设定"}
        </span>
        <span className="text-2xs text-ink-3">拖放设定到此处添加标签页</span>
      </div>

      {/* tab + 操作同行 */}
      <div
        className="flex shrink-0 items-center gap-3 px-4 py-2"
        style={{ borderBottom: "1px solid rgb(238 236 230)" }}
      >
        {(
          [
            ["detail", "详情"],
            ["relation", "关系"],
          ] as ["detail" | "relation", string][]
        ).map(([k, label]) => (
          <button
            key={k}
            onClick={() => setTab(k)}
            className={
              "border-b-2 pb-0.5 text-xs transition-colors " +
              (tab === k ? "border-accent font-medium text-accent" : "border-transparent text-ink-3")
            }
          >
            {label}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-1.5">
          <button className="flex items-center gap-1 rounded px-2 py-1 text-2xs text-ink-2 hover:bg-line/50">
            <IconGear size={11} />
            交给助手
          </button>
          <button className="flex items-center gap-1 rounded px-2 py-1 text-2xs text-ink-2 hover:bg-line/50">
            <IconSparkle size={11} />
            AI 智能补全
          </button>
          <button className="flex items-center gap-1 rounded px-2 py-1 text-2xs text-ink-2 hover:bg-line/50">
            <IconDoc size={11} />
            插图
          </button>
          <button onClick={onClose} className="rounded px-2 py-1 text-2xs text-ink-3 hover:bg-line/50">
            取消
          </button>
          <button
            onClick={() => void save()}
            disabled={saving}
            className="rounded px-3 py-1 text-2xs text-white hover:opacity-90 disabled:opacity-40"
            style={{ background: "rgb(52 84 71)" }}
          >
            {saving ? "保存中" : "保存更改"}
          </button>
        </div>
      </div>

      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}
      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}

      {/* 主体 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {tab === "detail" ? (
          <>
            {/* 类型 + 名称 */}
            <div className="mb-3 flex flex-col items-center gap-2">
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                disabled={!!asset}
                className="rounded-full px-3 py-0.5 text-2xs"
                style={{ background: "rgb(238 236 230)", color: "rgb(92 93 97)", border: "none" }}
              >
                {ASSET_KINDS.map((k) => (
                  <option key={k.key} value={k.key}>
                    {k.label}
                  </option>
                ))}
              </select>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="设定名"
                className="w-full bg-transparent text-center text-xl font-semibold outline-none"
                style={{ color: "rgb(51 52 56)" }}
              />
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setAliases([...aliases, ""])}
                  className="rounded border border-dashed px-2 py-0.5 text-2xs text-ink-3"
                  style={{ borderColor: "rgb(214 210 202)" }}
                >
                  + 别名
                </button>
                <button
                  onClick={() => setTags([...tags, ""])}
                  className="rounded border border-dashed px-2 py-0.5 text-2xs text-ink-3"
                  style={{ borderColor: "rgb(214 210 202)" }}
                >
                  + 标签
                </button>
                {aliases.map((a, i) => (
                  <input
                    key={`al-${i}`}
                    value={a}
                    onChange={(e) => setAliases(aliases.map((x, j) => (j === i ? e.target.value : x)))}
                    placeholder="别名"
                    className="w-16 rounded px-1.5 py-0.5 text-2xs outline-none"
                    style={{ background: "rgb(245 244 239)" }}
                  />
                ))}
                {tags.map((t, i) => (
                  <input
                    key={`tg-${i}`}
                    value={t}
                    onChange={(e) => setTags(tags.map((x, j) => (j === i ? e.target.value : x)))}
                    placeholder="标签"
                    className="w-16 rounded px-1.5 py-0.5 text-2xs outline-none"
                    style={{ background: "rgb(245 244 239)" }}
                  />
                ))}
              </div>
            </div>

            {/* 设定详述 */}
            <Section title="设定详述">
              {readonlyDetail ? (
                <div
                  className="rounded px-3 py-2 text-2xs leading-relaxed"
                  style={{ background: "rgb(248 247 243)", color: "rgb(92 93 97)" }}
                >
                  {readonlyNote || "该资产来自共享 canon 数据文件，正文只读。改「简述」即可影响 AI 装配。"}
                </div>
              ) : (
                <textarea
                  value={detail}
                  onChange={(e) => setDetail(e.target.value)}
                  placeholder="双击这里输入大段的设定背景故事、外貌描写、来历等内容..."
                  className="min-h-[160px] w-full resize-y bg-transparent text-sm leading-relaxed outline-none"
                  style={{ color: "rgb(51 52 56)" }}
                />
              )}
            </Section>

            {/* 简述（我们的字段，保留） */}
            <Section title="简述">
              <input
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                placeholder="一句话概述（装配给 AI 用）"
                className="w-full bg-transparent text-sm outline-none"
                style={{ color: "rgb(51 52 56)" }}
              />
            </Section>

            {/* 核心属性 */}
            <Section title="核心属性">
              <button
                className="rounded border border-dashed px-3 py-1 text-2xs text-ink-3"
                style={{ borderColor: "rgb(214 210 202)" }}
              >
                + 新增属性
              </button>
            </Section>

            {/* AI 可见性 */}
            <Section title="AI 可见性">
              <Toggle
                label="对 AI 隐藏"
                desc="开启后，该条目不装配进任何 AI 上下文"
                on={hidden}
                onChange={setHidden}
              />
              <div className="mt-2">
                <Toggle
                  label="按卷渐进开放"
                  desc="仅当小说最新进度到达所选卷时，才对 AI 可见"
                  on={revealVol > 0}
                  onChange={(v) => setRevealVol(v ? 1 : 0)}
                />
                {revealVol > 0 && (
                  <div className="mt-1.5 flex items-center gap-2 pl-1">
                    <span className="text-2xs text-ink-3">从第</span>
                    <input
                      type="number"
                      min={1}
                      max={999}
                      value={revealVol}
                      onChange={(e) => setRevealVol(Number(e.target.value))}
                      className="w-14 rounded px-1.5 py-0.5 text-2xs outline-none"
                      style={{ background: "rgb(245 244 239)" }}
                    />
                    <span className="text-2xs text-ink-3">卷起可见</span>
                  </div>
                )}
              </div>
            </Section>
          </>
        ) : (
          <p className="py-6 text-center text-xs text-ink-3">
            关系 tab：设定之间的关系边
            <br />
            <span className="text-2xs">（保存后可在「角色/设定」详情里加关系）</span>
          </p>
        )}
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-4">
      <h3 className="mb-1.5 flex items-center gap-1.5 text-[13px] font-medium" style={{ color: "rgb(51 52 56)" }}>
        <span className="text-2xs text-ink-3">❖</span>
        {title}
      </h3>
      {children}
    </section>
  );
}

function Toggle({
  label,
  desc,
  on,
  onChange,
}: {
  label: string;
  desc: string;
  on: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <button
      onClick={() => onChange(!on)}
      className="flex w-full items-start gap-3 text-left"
    >
      <span className="min-w-0 flex-1">
        <span className="block text-xs" style={{ color: "rgb(51 52 56)" }}>
          {label}
        </span>
        <span className="block text-2xs text-ink-3">{desc}</span>
      </span>
      <span
        className="mt-0.5 flex h-4 w-8 shrink-0 items-center rounded-full p-0.5 transition-colors"
        style={{ background: on ? "rgb(52 84 71)" : "rgb(214 210 202)" }}
      >
        <span
          className="h-3 w-3 rounded-full bg-white transition-transform"
          style={{ transform: on ? "translateX(16px)" : "translateX(0)" }}
        />
      </span>
    </button>
  );
}
