import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import { IconClose, IconDoc } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";
import { toggleWithViewTransition } from "@/components/ui/viewTransition";
import { CardFootActions, CardToolbar, CardWindowButtons } from "./CardToolbar";
import { suspenseStatus } from "./status";
import { ASSET_KINDS } from "./assetTypes";

/**
 * 新设定 / 编辑设定 悬浮卡（照旧稿「新设定」弹窗实测 2026-11-30）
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
  onHandoff,
  onUpgrade,
}: {
  bookId: string;
  /** 传 null 表示新建 */
  asset: {
    id: string;
    kind: string;
    name: string;
    summary: string;
    hidden_from_ai: boolean;
    reveal_volume: number;
    aliases?: string[];
    tags?: string[];
    attributes?: { k: string; v: string }[];
  } | null;
  /** 新建时的默认类型（旧稿新建设定/新建角色菜单项区分） */
  initialKind?: string;
  onClose: () => void;
  onSaved: () => void;
  /** 交给右侧 AI 会话：父级负责打开面板并预填输入框 */
  onHandoff?: (text: string) => void;
  /** 付费门：打开订阅/升级入口（未配置时按钮显示为不可用） */
  onUpgrade?: () => void;
}) {
  const [name, setName] = useState(asset?.name ?? "");
  const [kind, setKind] = useState(asset?.kind ?? initialKind ?? "setting");
  const [detail, setDetail] = useState("");
  const [summary, setSummary] = useState(asset?.summary ?? "");
  const [hidden, setHidden] = useState(asset?.hidden_from_ai ?? false);
  const [revealVol, setRevealVol] = useState(asset?.reveal_volume ?? 0);
  const status = asset?.kind === "suspense" ? suspenseStatus(summary) : "";
  const [aliases, setAliases] = useState<string[]>(asset?.aliases ?? []);
  const [tags, setTags] = useState<string[]>(asset?.tags ?? []);
  const [attrs, setAttrs] = useState<{ k: string; v: string }[]>(asset?.attributes ?? []);
  const [tab, setTab] = useState<"detail" | "relation">("detail");
  const tabsRef = useRef<HTMLDivElement>(null);
  const [tabInk, setTabInk] = useState({ x: 0, w: 0 });
  const [tabsReady, setTabsReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [nameInvalid, setNameInvalid] = useState(false);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const [collapsed, setCollapsed] = useState(false);
  /** AI 补全进行中 */
  const [aiBusy, setAiBusy] = useState(false);
  // 最大化（旧稿顶栏 ⤢：展开到近全屏，再点还原）
  const [maximized, setMaximized] = useState(false);
  // 共享 canon 文件（characters.json 等）→ 详述只读，避免覆写整份数据
  const [readonlyDetail, setReadonlyDetail] = useState(false);
  const [readonlyNote, setReadonlyNote] = useState("");
  const [fullDetail, setFullDetail] = useState("");
  const [showFullDetail, setShowFullDetail] = useState(false);
  // 共享分类 md（canon/设定.md / 角色.md / 伏笔.md）：正文可编辑，但只替换当前段/行
  const [sharedMd, setSharedMd] = useState(false);

  // 拖动
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const root = tabsRef.current;
    const el = root?.querySelector<HTMLElement>(`[data-tab="${tab}"]`);
    if (!root || !el) return;
    setTabInk({ x: el.offsetLeft, w: el.offsetWidth });
    setTabsReady(true);
  }, [tab]);

  // 初始居中
  useEffect(() => {
    const w = 680;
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

  // 已有资产 → 先重置身份字段，再载入正文（避免切换卡片沿用上一张的标题）
  useEffect(() => {
    if (!asset) return;
    setName(asset.name);
    setKind(asset.kind);
    setSummary(asset.summary);
  }, [asset]);

  // 已有资产 → 载入全文
  useEffect(() => {
    if (!asset) return;
    let alive = true;
    (async () => {
      try {
        const r = await api.readAsset(bookId, asset.id);
        if (!alive) return;
        // 共享 canon 文件（一个文件装几十条）不返回全文，详述只读；
        // 但 0→1 的三本分类 md（设定/角色/伏笔）返回全文，只读展示。
        const ro = (r as { readonly?: boolean }).readonly === true;
        const showFull = (r as { show_full_text?: boolean }).show_full_text === true;
        setReadonlyDetail(ro);
        setSharedMd(showFull);
        setReadonlyNote((r as { note?: string }).note ?? "");
        setDetail(ro && !showFull ? "" : r.text);
        setFullDetail((r as { full_text?: string }).full_text ?? "");
        setShowFullDetail(false);
        // 卡片切换时必须重置身份字段；否则会沿用上一张卡的名字（表现为
        // 点“规则与代价”却显示“伏笔：F001”）。
        setName(r.asset.name);
        setKind(r.asset.kind);
        setSummary(r.asset.summary);
        setHidden(r.asset.hidden_from_ai);
        setRevealVol(r.asset.reveal_volume);
        setAliases(r.asset.aliases ?? []);
        setTags(r.asset.tags ?? []);
        setAttrs(r.asset.attributes ?? []);
      } catch {
        /* 忽略 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, asset]);

  /** 设定名为空：报错 + 抖动，并把字段滚回视野，避免弹窗滚到底时只听见报错看不见人 */
  function flagNameInvalid(message: string) {
    setErr(message);
    setNameInvalid(false);
    requestAnimationFrame(() => {
      setNameInvalid(true);
      const el = nameInputRef.current;
      if (!el) return;
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      el.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
      el.focus({ preventScroll: true });
    });
  }

  /** AI 智能补全：按用户填的要求补一段详述，追加到详述区，人确认后再保存 */
  async function aiComplete(instruction: string) {
    if (!name.trim()) {
      flagNameInvalid("先填设定名，AI 才知道补什么");
      return;
    }
    setAiBusy(true);
    setErr("");
    setMsg("");
    try {
      const kindText = ASSET_KINDS.find((k) => k.key === kind)?.label ?? kind;
      const base =
        `名称：${name}\n类型：${kindText}\n` +
        `已有内容（既定资料，不要改动，只补充空缺、丰富描述）：\n${detail.trim() || "（暂无）"}`;
      const r = await api.aiTextTask(
        bookId,
        "custom",
        base,
        "你是小说设定编辑。请根据以下需求生成/补全这个设定的详细信息。\n" +
          `用户需求：${instruction}\n` +
          "要求：200–400 字，分 2–3 个自然段；具体、可感、有细节，不要空泛形容词；" +
          "不要复述设定名；只输出设定正文本身，不要标题、不要解释、不要 markdown 标记。",
      );
      const out = (r.text || "").trim();
      if (!out) {
        setErr("AI 返回为空，稍后再试");
      } else {
        setDetail((d) => (d.trim() ? d.trimEnd() + "\n\n" + out : out));
        setMsg("AI 已补全，确认后点「保存更改」");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "AI 补全失败");
    } finally {
      setAiBusy(false);
    }
  }

  async function save() {
    if (!name.trim()) {
      flagNameInvalid("设定名不能为空");
      return;
    }
    setSaving(true);
    setMsg("");
    setErr("");
    setNameInvalid(false);
    // 空行不落库（旧稿：别名/标签/属性都是可空数组）
    const cleanAliases = aliases.map((s) => s.trim()).filter(Boolean);
    const cleanTags = tags.map((s) => s.trim()).filter(Boolean);
    const cleanAttrs = attrs.map((a) => ({ k: a.k.trim(), v: a.v.trim() })).filter((a) => a.k);
    try {
      if (asset) {
        await api.updateAsset(bookId, asset.id, {
          name: name.trim(),
          summary,
          ...(readonlyDetail ? {} : { text: detail }),
          hidden_from_ai: hidden,
          reveal_volume: revealVol,
          aliases: cleanAliases,
          tags: cleanTags,
          attributes: cleanAttrs,
        });
      } else {
        await api.createAsset(bookId, {
          kind,
          name: name.trim(),
          summary,
          text: detail || `# ${name.trim()}\n\n`,
          aliases: cleanAliases,
          tags: cleanTags,
          attributes: cleanAttrs,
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

  const shownDetail = showFullDetail && fullDetail ? fullDetail : detail;

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="asset-collapsed"
        style={{ left: pos.x, top: pos.y }}
        title="点击展开设定卡"
      >
        <IconDoc size={13} />
        <span className="truncate">{name || "新设定"}</span>
        <span className="asset-collapsed-hint">设定</span>
      </button>
    );
  }

  return (
    <div
      ref={cardRef}
      className="dlg asset-card fixed flex flex-col overflow-hidden"
      style={{
        left: maximized ? 24 : pos.x,
        top: maximized ? 24 : pos.y,
        width: maximized ? "calc(100vw - 48px)" : "min(680px, calc(100vw - 32px))",
        maxHeight: maximized ? "calc(100vh - 48px)" : `calc(100vh - ${pos.y}px - 16px)`,
        height: maximized ? "calc(100vh - 48px)" : undefined,
        zIndex: 60,
        viewTransitionName: `asset-setting-${asset?.id ?? "new"}`,
      } as CSSProperties}
    >
      <EscToClose onClose={onClose} />
      {/* 顶栏（拖动区） */}
      <div
        className="dlg-head asset-card-head"
        onMouseDown={(e) => {
          drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y };
          document.body.style.cursor = "grabbing";
        }}
        onDoubleClick={() => setCollapsed(true)}
      >
        <span className="dlg-title">
          {asset ? "编辑设定" : "新设定"}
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

      {/* 标签页行 */}
      <div className="dlg-toolbar dlg-toolbar-quiet">
        <span className="tab-chip">{name || "新设定"}</span>
        <span className="dlg-sub">拖放设定到此处添加标签页</span>
      </div>

      {/* tab + 操作同行 */}
      <div className="dlg-toolbar">
        <div
          ref={tabsRef}
          className="asset-editor-tabs"
          data-ready={tabsReady}
          style={{ "--tab-x": `${tabInk.x}px`, "--tab-w": `${tabInk.w}px` } as CSSProperties}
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
              className={"tab" + (tab === k ? " is-on" : "")}
              data-tab={k}
              data-on={tab === k}
              aria-pressed={tab === k}
            >
              {label}
            </button>
          ))}
          <span className="asset-tab-ink-soft" aria-hidden="true" />
          <span className="asset-tab-ink" aria-hidden="true" />
        </div>
        <CardToolbar
          helpLabel="?"
          helpTitle="设定卡怎么填"
          helpLines={[
            "先定类型和名称，再补边界、规则和核心属性。稳定事实写卡里，长备注放文档区。",
            "新建设定后先确认类型是否正确。",
            "AI 只会补充当前卡片，完成后还需要你手动保存。",
          ]}
          handoffItems={[
            {
              label: "衍生相关设定",
              prompt: `我在写设定「${name || "未命名"}」，请基于它衍生 3 个与之强相关的设定（地点/物品/组织），每个给名称、一句话简述、以及它与本设定的关系。`,
            },
            {
              label: "用规则生出剧情",
              prompt: `设定「${name || "未命名"}」如下：\n${detail || summary || "（还没有内容）"}\n\n请用这个设定的规则推导出 3 个可能发生的剧情冲突，每个 2-3 句，要能直接写进章节。`,
            },
            {
              label: "完善当前设定",
              prompt: `帮我完善设定「${name || "未命名"}」：\n${detail || summary || "（还没有内容）"}`,
            },
            {
              label: "从公共库找参考",
              prompt: `我想给设定「${name || "未命名"}」找参考。请先问我：这个设定属于什么类型、想要什么调性，再给 3 个同类作品里的经典处理方式。`,
            },
            {
              label: "保存当前材料为文档",
              prompt: `把下面这段设定材料整理成一份结构清晰的文档（含标题、分节、要点）：\n${detail || summary || "（还没有内容）"}`,
            },
          ]}
          onHandoff={onHandoff}
          aiTitle="AI 智能补全设定"
          aiHint="输入补全要求，按 Enter 生成；结果填进卡片，不会自动保存。"
          onAi={aiComplete}
          aiBusy={aiBusy}
          imageLabel="生成或上传插图"
          gateText="图片生成功能仅订阅用户可使用。"
          onUpgrade={onUpgrade}
          onClose={onClose}
          onSave={() => void save()}
          saving={saving}
        />
      </div>

      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}
      {err && <p id="asset-editor-err" className="px-4 pt-2 text-2xs text-danger">{err}</p>}

      {/* 主体 */}
      <div className="dlg-body min-h-0 flex-1 overflow-y-auto">
        {tab === "detail" ? (
          <>
            {/* 类型 + 名称 */}
            <div className="mb-3 flex flex-col items-center gap-2">
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                disabled={!!asset}
                className="chip-select"
              >
                {ASSET_KINDS.map((k) => (
                  <option key={k.key} value={k.key}>
                    {k.label}
                  </option>
                ))}
              </select>
              <input
                ref={nameInputRef}
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  if (nameInvalid) {
                    setNameInvalid(false);
                    setErr("");
                  }
                }}
                placeholder="设定名"
                className="asset-name-input"
                data-invalid={nameInvalid ? "true" : undefined}
                aria-invalid={nameInvalid || undefined}
                aria-describedby={err ? "asset-editor-err" : undefined}
                disabled={!!asset && sharedMd}
                title={sharedMd ? "共享 canon 卡名是定位键，不能在这里改名；需要改名请改源文件标题" : undefined}
              />
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setAliases([...aliases, ""])}
                  className="chip-add"
                >
                  + 别名
                </button>
                <button
                  type="button"
                  onClick={() => setTags([...tags, ""])}
                  className="chip-add"
                >
                  + 标签
                </button>
                {aliases.map((a, i) => (
                  <input
                    key={`al-${i}`}
                    value={a}
                    onChange={(e) => setAliases(aliases.map((x, j) => (j === i ? e.target.value : x)))}
                    placeholder="别名"
                    className="field-xs w-16"
                  />
                ))}
                {tags.map((t, i) => (
                  <input
                    key={`tg-${i}`}
                    value={t}
                    onChange={(e) => setTags(tags.map((x, j) => (j === i ? e.target.value : x)))}
                    placeholder="标签"
                    className="field-xs w-16"
                  />
                ))}
              </div>
            </div>

            {/* 设定详述 */}
            <Section
              title="设定详述"
              meta={shownDetail.trim() ? `${shownDetail.trim().length.toLocaleString()} 字` : "未填写"}
            >
              {readonlyDetail ? (
                <div className="asset-readonly">
                  <p className="mb-1">{readonlyNote || "该资产来自共享 canon 数据文件，正文只读。改「简述」即可影响 AI 装配。"}</p>
                  {fullDetail && fullDetail !== detail && (
                    <button
                      type="button"
                      className="chip-add mb-2"
                      onClick={() => setShowFullDetail((v) => !v)}
                    >
                      {showFullDetail ? "查看本节" : "查看全文"}
                    </button>
                  )}
                  {shownDetail.trim() && (
                    <pre className="max-h-60 overflow-y-auto whitespace-pre-wrap font-serif text-xs leading-relaxed">
                      {shownDetail}
                    </pre>
                  )}
                </div>
              ) : (
                <>
                  {sharedMd && readonlyNote && (
                    <p className="mb-1 text-2xs leading-relaxed text-ink-3">{readonlyNote}</p>
                  )}
                  <textarea
                    value={detail}
                    onChange={(e) => setDetail(e.target.value)}
                    placeholder="双击这里输入大段的设定背景故事、外貌描写、来历等内容..."
                    className="asset-prose-input min-h-[160px] resize-y"
                  />
                </>
              )}
            </Section>

            {/* 简述：自有资产可写；共享 canon 卡自动从原文提取，只读展示，避免两份内容互相打架 */}
            <Section
              title={sharedMd ? "简述（自动摘要）" : "简述"}
              meta={summary.trim() ? `${summary.trim().length} 字` : "未填写"}
            >
              {sharedMd ? (
                <div className="asset-readonly">
                  <p className="mb-1">不是另一份独立文案：从上面的「设定详述」自动提取，只读；改详述它就会跟着变。</p>
                  <pre className="max-h-24 overflow-y-auto whitespace-pre-wrap font-serif text-xs leading-relaxed">
                    {summary.trim() || "（空）"}
                  </pre>
                </div>
              ) : (
                <input
                  value={summary}
                  onChange={(e) => setSummary(e.target.value)}
                  placeholder="一句话概述（装配给 AI 用）"
                  className="asset-line-input"
                />
              )}
            </Section>

            {/* 核心属性（旧稿：+ 新增属性，可增删） */}
            <Section
              title="核心属性"
              meta={`${attrs.filter((a) => a.k.trim() || a.v.trim()).length} 项`}
            >
              <div className="flex flex-col gap-1">
                {attrs.length === 0 ? (
                  <button
                    type="button"
                    className="asset-empty-add"
                    onClick={() => setAttrs([{ k: "", v: "" }])}
                  >
                    <span className="asset-empty-add-main">+ 添加第一条核心属性</span>
                    <span className="asset-empty-add-hint">键值对会随设定一起装配给 AI</span>
                  </button>
                ) : (
                  <>
                    {attrs.map((a, i) => (
                      <div key={`attr-${i}`} className="flex items-center gap-1.5">
                        <input
                          value={a.k}
                          onChange={(e) =>
                            setAttrs(attrs.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))
                          }
                          placeholder="属性名"
                          className="field-xs w-24"
                        />
                        <input
                          value={a.v}
                          onChange={(e) =>
                            setAttrs(attrs.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))
                          }
                          placeholder="值"
                          className="field-xs min-w-0 flex-1"
                        />
                        <button
                          onClick={() => setAttrs(attrs.filter((_, j) => j !== i))}
                          className="tool-btn"
                          title="删除该属性"
                        >
                          <IconClose size={11} />
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      onClick={() => setAttrs([...attrs, { k: "", v: "" }])}
                      className="chip-add self-start"
                    >
                      + 新增属性
                    </button>
                  </>
                )}
              </div>
            </Section>

            {/* AI 可见性 */}
            <Section
              title="AI 可见性"
              meta={hidden ? "已隐藏" : revealVol > 0 ? `第 ${revealVol} 卷起可见` : "装配中"}
            >
              <div className="asset-setting-list">
                <Toggle
                  label="对 AI 隐藏"
                  desc="开启后，该条目不装配进任何 AI 上下文"
                  on={hidden}
                  onChange={setHidden}
                />
                <div className="asset-setting-divider" aria-hidden="true" />
                <Toggle
                  label="按卷渐进开放"
                  desc="仅当小说最新进度到达所选卷时，才对 AI 可见"
                  on={revealVol > 0}
                  onChange={(v) => setRevealVol(v ? 1 : 0)}
                />
                {revealVol > 0 && (
                  <div className="mb-2 mt-1 flex items-center gap-2 pl-3">
                    <span className="text-2xs text-ink-3">从第</span>
                    <input
                      type="number"
                      min={1}
                      max={999}
                      value={revealVol}
                      onChange={(e) => setRevealVol(Number(e.target.value))}
                      className="w-14 rounded px-1.5 py-0.5 text-2xs outline-none"
                      style={{ background: "rgb(var(--well))" }}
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

      <CardFootActions
        onClose={onClose}
        onSave={() => void save()}
        saving={saving}
        hint="Esc 关闭 · 保存后写回 canon 与索引"
      />
    </div>
  );
}

function Section({
  title,
  meta,
  children,
}: {
  title: string;
  meta?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="mb-4">
      <div className="asset-section-head">
        <h3 className="asset-section-title">
          <span className="sec-tick" aria-hidden />
          {title}
        </h3>
        {meta != null && <span className="asset-section-meta">{meta}</span>}
      </div>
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
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      data-on={on}
      onClick={() => onChange(!on)}
      className="ph-pwr flex w-full items-start gap-3 rounded-lg px-1 py-1 text-left transition-colors hover:bg-black/[0.02]"
    >
      <span className="min-w-0 flex-1">
        <span className="block text-xs text-ink">
          {label}
        </span>
        <span className="block text-2xs text-ink-3">{desc}</span>
      </span>
      <span className="mt-0.5 flex shrink-0 items-center gap-2">
        <span className="ph-pwr-state">{on ? "开" : "关"}</span>
        <span className="ph-pwr-led" aria-hidden />
        <span className="ph-pwr-track">
          <span className="ph-pwr-knob" />
        </span>
      </span>
    </button>
  );
}
