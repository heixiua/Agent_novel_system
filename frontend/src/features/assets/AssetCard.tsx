import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/api/client";
import type { Asset, AssetRelation } from "@/api/types";
import { suspenseStatus } from "./status";

/**
 * 设定卡（对标马良「新设定」弹窗）
 * 两个 tab：详情 / 关系
 * 详情：名称、简述、正文（无边框流式）、AI 可见性（对AI隐藏 + 按卷渐进）
 * 关系：出入关系边，可添加/删除
 *
 * 低边框：字段靠间距与 ❖ 标记区分，不用卡片框；只有输入控件有边框。
 */
export function AssetCard({
  bookId,
  asset,
  onClose,
  onChanged,
}: {
  bookId: string;
  asset: Asset;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [tab, setTab] = useState<"detail" | "relations">("detail");
  const tabsRef = useRef<HTMLDivElement>(null);
  const [underline, setUnderline] = useState({ x: 0, w: 0 });
  const [tabsReady, setTabsReady] = useState(false);
  const [text, setText] = useState("");
  const [summary, setSummary] = useState(asset.summary);
  const [hidden, setHidden] = useState(asset.hidden_from_ai);
  const [revealVol, setRevealVol] = useState(asset.reveal_volume);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const status = asset.kind === "suspense" ? suspenseStatus(summary) : "";

  const [relations, setRelations] = useState<AssetRelation[]>([]);
  const [allAssets, setAllAssets] = useState<Asset[]>([]);
  const [newTo, setNewTo] = useState("");
  const [newLabel, setNewLabel] = useState("");

  // #32 双弹簧下划线：先量 active tab，再交给 CSS 做 220/380ms 两层追赶
  useLayoutEffect(() => {
    const root = tabsRef.current;
    const el = root?.querySelector<HTMLElement>(`[data-tab="${tab}"]`);
    if (!root || !el) return;
    setUnderline({ x: el.offsetLeft, w: el.offsetWidth });
    setTabsReady(true);
  }, [tab, relations.length]);

  // 自动识别（LLM 抽取 → 人眼确认 → 落库）
  const [extracting, setExtracting] = useState(false);
  const [candidates, setCandidates] = useState<
    { from: string; to: string; label: string; symmetric: boolean; evidence: string; chapter: number }[] | null
  >(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [extractMsg, setExtractMsg] = useState("");

  const loadRelations = useCallback(async () => {
    try {
      const r = await api.listRelations(bookId, asset.id);
      setRelations(r.relations);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "关系加载失败");
    }
  }, [bookId, asset.id]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await api.readAsset(bookId, asset.id);
        if (!alive) return;
        setText(r.text);
        setSummary(r.asset.summary);
        setHidden(r.asset.hidden_from_ai);
        setRevealVol(r.asset.reveal_volume);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "读取失败");
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, asset.id]);

  useEffect(() => {
    if (tab !== "relations") return;
    void loadRelations();
    (async () => {
      try {
        const r = await api.listAssets(bookId);
        setAllAssets(r.assets.filter((a) => a.id !== asset.id));
      } catch {
        /* 忽略 */
      }
    })();
  }, [tab, loadRelations, bookId, asset.id]);

  async function save() {
    setSaving(true);
    setMsg("");
    try {
      await api.updateAsset(bookId, asset.id, { text, summary, hidden_from_ai: hidden, reveal_volume: revealVol });
      setMsg("已保存");
      setEditing(false);
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function addRelation() {
    if (!newTo) return;
    try {
      await api.createRelation(bookId, asset.id, { from_id: asset.id, to_id: newTo, label: newLabel });
      setNewTo("");
      setNewLabel("");
      await loadRelations();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "添加失败");
    }
  }

  async function removeRelation(id: string) {
    try {
      await api.deleteRelation(bookId, asset.id, id);
      await loadRelations();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除失败");
    }
  }

  /** 自动识别：先预览（不落库），人眼勾选后再确认 */
  async function runExtract() {
    setExtracting(true);
    setExtractMsg("");
    setCandidates(null);
    try {
      const r = await api.extractRelations(bookId, { chapterLimit: 6, maxChars: 5000 });
      if (!r.ok) {
        setErr("抽取失败");
      } else {
        const rels = r.relations ?? [];
        setCandidates(rels);
        setPicked(new Set(rels.map((_, i) => i))); // 默认全选
        setExtractMsg(
          `抽出 ${r.raw_count ?? 0} 条，校验通过 ${rels.length} 条` +
            (r.rejected_count ? `，拒绝 ${r.rejected_count} 条` : ""),
        );
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "抽取失败");
    } finally {
      setExtracting(false);
    }
  }

  async function confirmExtract() {
    if (!candidates) return;
    const chosen = candidates.filter((_, i) => picked.has(i));
    if (!chosen.length) return;
    try {
      const r = await api.extractRelations(bookId, { accept: chosen as unknown as Record<string, unknown>[] });
      setExtractMsg(`已入库 ${r.created ?? 0} 条，跳过 ${r.skipped ?? 0} 条`);
      setCandidates(null);
      setPicked(new Set());
      await loadRelations();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "确认失败");
    }
  }

  function togglePick(i: number) {
    setPicked((prev) => {
      const n = new Set(prev);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 顶栏 */}
      <div className="flex shrink-0 items-center gap-3 px-6 py-3">
        <h2 className="font-serif text-lg font-semibold">{asset.name}</h2>
        <span className="rounded-full bg-line/60 px-2 py-0.5 text-xs text-ink-3">{asset.kind}</span>
        {status && (
          <span className="max-w-[45%] truncate whitespace-nowrap text-xs text-ink-3" title={status}>
            {status}
          </span>
        )}
        <div className="ml-auto flex items-center gap-2">
          {msg && <span className="text-sm text-accent">{msg}</span>}
          {err && <span className="text-sm text-danger">{err}</span>}
          <button
            onClick={() => setEditing((v) => !v)}
            className="rounded-md px-3 py-1 text-sm text-ink-2 hover:bg-line/60"
          >
            {editing ? "预览" : "编辑"}
          </button>
          {editing && (
            <button
              onClick={() => void save()}
              disabled={saving}
              className="rounded-md bg-ink px-4 py-1 text-sm text-white hover:opacity-90 disabled:opacity-40"
            >
              {saving ? "保存中…" : "保存"}
            </button>
          )}
          <button onClick={onClose} className="px-2 text-lg text-ink-3 hover:text-ink" aria-label="关闭">
            ×
          </button>
        </div>
      </div>

      {/* tab 行 */}
      <div className="shrink-0 px-6">
        <div
          ref={tabsRef}
          className="asset-tabs flex gap-5 text-sm"
          role="tablist"
          data-ready={tabsReady}
          style={{ "--tab-x": `${underline.x}px`, "--tab-w": `${underline.w}px` } as CSSProperties}
        >
          {(
            [
              ["detail", "详情"],
              ["relations", `关系${relations.length ? ` (${relations.length})` : ""}`],
            ] as ["detail" | "relations", string][]
          ).map(([k, label]) => (
            <button
              key={k}
              role="tab"
              aria-selected={tab === k}
              onClick={() => setTab(k)}
              data-tab={k}
              data-on={tab === k}
              className="asset-tab"
            >
              {label}
            </button>
          ))}
          <span className="asset-tab-ink-soft" aria-hidden="true" />
          <span className="asset-tab-ink" aria-hidden="true" />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-10 pb-16 pt-4">
        {tab === "detail" ? (
          <>
            {/* 简述 */}
            <section className="mb-6">
              <h3 className="mb-2 flex items-center gap-2 font-serif text-base font-semibold text-ink">
                <span className="text-xs text-ink-3">❖</span>简述
              </h3>
              {editing ? (
                <textarea
                  value={summary}
                  onChange={(e) => setSummary(e.target.value)}
                  rows={2}
                  className="w-full resize-y rounded-md border border-line bg-sidebar px-3 py-2 font-serif text-base outline-none focus:border-accent"
                />
              ) : (
                <p className="whitespace-pre-wrap font-serif text-base leading-[1.95] text-ink">
                  {summary || <span className="text-ink-3">（无）</span>}
                </p>
              )}
            </section>

            {/* 设定详述 */}
            <section className="mb-6">
              <h3 className="mb-2 flex items-center gap-2 font-serif text-base font-semibold text-ink">
                <span className="text-xs text-ink-3">❖</span>设定详述
              </h3>
              {editing ? (
                <textarea
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  spellCheck={false}
                  className="min-h-[40vh] w-full resize-y rounded-md border border-line bg-sidebar px-3 py-2 font-serif text-base leading-[1.95] outline-none focus:border-accent"
                />
              ) : (
                <div className="whitespace-pre-wrap font-serif text-base leading-[1.95] text-ink">
                  {text || <span className="text-ink-3">（空）</span>}
                </div>
              )}
            </section>

            {/* AI 可见性 */}
            <section>
              <h3 className="mb-2 flex items-center gap-2 font-serif text-base font-semibold text-ink">
                <span className="text-xs text-ink-3">❖</span>AI 可见性
              </h3>
              <label className="mb-3 flex cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  checked={hidden}
                  onChange={(e) => setHidden(e.target.checked)}
                  className="mt-1 accent-[rgb(var(--accent))]"
                />
                <span>
                  <span className="block text-sm text-ink">对 AI 隐藏</span>
                  <span className="block text-xs text-ink-3">
                    开启后，该条目不会装配进任何 AI 上下文（作者藏牌）
                  </span>
                </span>
              </label>
              <label className="flex items-center gap-3">
                <span className="text-sm text-ink">按卷渐进开放</span>
                <input
                  type="number"
                  min={0}
                  max={999}
                  value={revealVol}
                  onChange={(e) => setRevealVol(Number(e.target.value))}
                  className="w-20 rounded-md border border-line bg-sidebar px-2 py-1 text-sm outline-none focus:border-accent"
                />
                <span className="text-xs text-ink-3">0 = 不限制；&gt;0 表示到该卷才对 AI 可见</span>
              </label>
            </section>
          </>
        ) : (
          <>
            {/* 关系列表 */}
            {relations.length === 0 && <p className="mb-4 text-sm text-ink-3">还没有关系</p>}
            <ul className="mb-6">
              {relations.map((r) => (
                <li key={r.id} className="flex items-baseline gap-2 py-1.5 text-sm">
                  <span className="text-xs text-ink-3">{r.direction === "out" ? "→" : "←"}</span>
                  <span className="text-ink">{r.other_name}</span>
                  {r.label && <span className="text-ink-2">· {r.label}</span>}
                  {r.symmetric && <span className="text-xs text-ink-3">（双向）</span>}
                  <button
                    onClick={() => void removeRelation(r.id)}
                    className="ml-auto text-xs text-ink-3 hover:text-danger"
                  >
                    删除
                  </button>
                </li>
              ))}
            </ul>

            {/* 添加关系 */}
            <section>
              <h3 className="mb-2 flex items-center gap-2 font-serif text-base font-semibold text-ink">
                <span className="text-xs text-ink-3">❖</span>添加关系
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={newTo}
                  onChange={(e) => setNewTo(e.target.value)}
                  className="rounded-md border border-line bg-sidebar px-3 py-1.5 text-sm outline-none focus:border-accent"
                >
                  <option value="">选择目标…</option>
                  {allAssets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}（{a.kind}）
                    </option>
                  ))}
                </select>
                <input
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                  placeholder="关系名，如 师徒 / 敌对"
                  className="rounded-md border border-line bg-sidebar px-3 py-1.5 text-sm outline-none focus:border-accent"
                />
                <button
                  onClick={() => void addRelation()}
                  disabled={!newTo}
                  className="rounded-md bg-ink px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40"
                >
                  添加
                </button>
              </div>
            </section>

            {/* 自动识别（LLM 抽取 → 人眼确认）*/}
            <section className="mt-8 border-t border-line pt-5">
              <h3 className="mb-2 flex items-center gap-2 text-[15px] font-semibold text-ink">
                <span className="text-xs text-ink-3">❖</span>从正文自动识别
              </h3>
              <p className="mb-3 text-xs leading-relaxed text-ink-3">
                扫正文让模型抽关系，**只出候选不落库**；你勾选后确认才写入。证据必须是原文片段，编造的会被机器拒掉。
              </p>
              <div className="mb-3 flex items-center gap-2">
                <button
                  onClick={() => void runExtract()}
                  disabled={extracting}
                  className="rounded-md bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40"
                >
                  {extracting ? "抽取中…" : "抽取关系候选"}
                </button>
                {extractMsg && <span className="text-xs text-accent">{extractMsg}</span>}
              </div>

              {candidates && candidates.length > 0 && (
                <div className="rounded-md bg-sidebar p-3">
                  <ul className="mb-3 max-h-[240px] space-y-1.5 overflow-y-auto">
                    {candidates.map((c, i) => (
                      <li key={`${c.from}-${c.to}-${c.label}-${i}`} className="flex items-start gap-2">
                        <input
                          type="checkbox"
                          checked={picked.has(i)}
                          onChange={() => togglePick(i)}
                          className="mt-1 accent-[rgb(var(--accent))]"
                        />
                        <span className="flex-1 text-sm text-ink">
                          {c.from} <span className="text-ink-3">—[{c.label}]→</span> {c.to}
                          <span className="ml-1 text-2xs text-ink-3">第{c.chapter}章</span>
                          <span className="mt-0.5 block truncate text-2xs text-ink-3">「{c.evidence}」</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => void confirmExtract()}
                      disabled={picked.size === 0}
                      className="rounded-md bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40"
                    >
                      确认入库（{picked.size} 条）
                    </button>
                    <button
                      onClick={() => {
                        setCandidates(null);
                        setPicked(new Set());
                        setExtractMsg("");
                      }}
                      className="text-sm text-ink-3 hover:text-ink"
                    >
                      取消
                    </button>
                  </div>
                </div>
              )}
              {candidates && candidates.length === 0 && (
                <p className="text-sm text-ink-3">没抽到合格关系（证据/人物名没过校验）</p>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
}
