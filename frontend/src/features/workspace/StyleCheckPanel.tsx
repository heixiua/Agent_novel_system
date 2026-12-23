import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type {
  DeaiReport,
  DeaiRewriteResult,
  ManuscriptAnnotationsResult,
  StyleCheckFingerprint,
  StyleCheckResult,
} from "@/api/types";

import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";

/**
 * 文风检查 / AI检测 面板（同屏两个页签，不新增页面）。
 *
 * 页签一「文风检查」（P0-4）：判据不是新造的——直接用 engine/gates/style_guard.py 的指纹
 * （中位句长 / 短句占比 / 文白度 / 对白占比 + 视角 + AI 味词），比「本章正文」和「这本书的文风基准」。
 * 三态必须分清：通过 / 有漂移 / 检不了（没基准或闸门挂了）。「检不了」不能画成绿色通过。
 *
 * 页签二「AI检测」（阶段B）：本地确定性扫描（零 token）：
 *   - AI 腔词表按段标红：段落号 + 命中词 + 次数 + 修改建议
 *   - 评分 0–100 四档（确认AI / 高度疑似AI / 疑似AI / 人工创作）+ 检测历史
 *   - 死气指纹（与生机感三闸共用一个词表）：先当是…再一想 / 零感叹号 / 段落 CV 低 …
 *   - 改写走已有 AI text-task → 用同一个 detect 再跑 → before_after 并排对比；
 *     候选文本不自动写盘，人点「采用」才进编辑区。
 */

export type StylePanelTab = "style" | "deai" | "debug";

const DEBUG_KIND_LABELS: { key: string; label: string }[] = [
  { key: "number_self_consistency", label: "数字自洽" },
  { key: "transaction_roles", label: "钱流/权责对齐" },
  { key: "proper_noun_ownership", label: "专名归属" },
  { key: "duplicate_sentences", label: "整句重复" },
  { key: "mental_template_repeat", label: "心理模板复读" },
  { key: "amount_motif_repeat", label: "账目复读" },
];

const DEBUG_AO_LABELS: { key: string; label: string }[] = [
  { key: "time_environment", label: "时间/环境" },
  { key: "character_state", label: "角色状态" },
  { key: "identity_tags", label: "身份标签" },
  { key: "signature_actions", label: "招牌动作" },
  { key: "ending_cliche", label: "结尾套话" },
];

const DEBUG_AY_LABELS: { key: string; label: string }[] = [
  { key: "cross_chapter_repeat", label: "跨章复读（仅提示）" },
];

const LABELS: { key: keyof StyleCheckFingerprint; name: string; unit?: string; digits: number }[] = [
  { key: "sent_mean", name: "中位句长", unit: "字", digits: 1 },
  { key: "short_ratio", name: "短句占比", digits: 3 },
  { key: "wenbai", name: "文白度", digits: 3 },
  { key: "dialogue_ratio", name: "对白占比", digits: 3 },
];

function fmt(v: number | undefined, digits: number): string {
  return typeof v === "number" ? v.toFixed(digits) : "—";
}

function bandClass(bandKey?: string): string {
  if (bandKey === "confirmed_ai" || bandKey === "high_suspect") return "text-danger";
  if (bandKey === "suspect") return "text-ink";
  return "text-accent";
}

function shortTs(ts: string): string {
  // 2026-12-20T05:12:33 -> 12-20 05:12
  return ts && ts.length >= 16 ? `${ts.slice(5, 10)} ${ts.slice(11, 16)}` : ts;
}

export function StyleCheckPanel({
  bookId,
  chapter,
  liveText,
  initialTab = "style",
  focusIssueIdx = null,
  onClose,
  onApplyText,
}: {
  bookId: string;
  chapter: number;
  /** 编辑区当前内容（未保存也能查）；为空则后端读磁盘 */
  liveText?: string;
  /** 从「文风检查」或「AI检测」入口打开时落在哪个页签 */
  initialTab?: StylePanelTab;
  /** 阶段AU：点正文旁注小标时，要定位到的 issue 序号（自动切到捉虫页签并重跑） */
  focusIssueIdx?: number | null;
  onClose: () => void;
  /** 采用 AI 检测里的改写候选 → 写进编辑区（不写盘，仍需人保存） */
  onApplyText?: (next: string) => void;
}) {
  const [tab, setTab] = useState<StylePanelTab>(initialTab);

  // ---- 文风检查（原有） ----
  const [r, setR] = useState<StyleCheckResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [seeded, setSeeded] = useState("");

  // ---- AI 检测（阶段B） ----
  const [deai, setDeai] = useState<DeaiReport | null>(null);
  const [deaiBusy, setDeaiBusy] = useState(false);
  const [deaiErr, setDeaiErr] = useState("");
  const [rw, setRw] = useState<DeaiRewriteResult | null>(null);
  const [rwBusy, setRwBusy] = useState(false);
  const [applied, setApplied] = useState(false);

  // ---- 一致性捉虫（阶段AK/AU · C3）：AK六类 + AO跨场账本，只用 P2 提示，不阻断 ----
  const [dbg, setDbg] = useState<ManuscriptAnnotationsResult | null>(null);
  const [dbgBusy, setDbgBusy] = useState(false);
  const [dbgErr, setDbgErr] = useState("");

  async function run() {
    setBusy(true);
    setErr("");
    try {
      const res = await api.styleCheck(bookId, chapter, liveText?.trim() ? liveText : undefined);
      setR(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "文风检查失败");
    } finally {
      setBusy(false);
    }
  }

  /** 内测 P2-01：没有基准时不能只说「检不了」，要给出「用本章建基准」这一步。 */
  async function seedBaseline() {
    setBusy(true);
    setErr("");
    try {
      const res = await api.createStyleBaseline(bookId, chapter, liveText?.trim() ? liveText : undefined);
      setSeeded(res.note || "基准已建");
      await run();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "建基准失败");
    } finally {
      setBusy(false);
    }
  }

  async function runDeai() {
    setDeaiBusy(true);
    setDeaiErr("");
    try {
      const res = await api.deaiDetect(bookId, chapter, liveText?.trim() ? liveText : undefined);
      setDeai(res);
    } catch (e) {
      setDeaiErr(e instanceof Error ? e.message : "AI 检测失败");
    } finally {
      setDeaiBusy(false);
    }
  }

  /** 去AI味改写 → 同一个 detect 自动复检 → 同屏 before_after */
  async function runRewrite() {
    setRwBusy(true);
    setDeaiErr("");
    setApplied(false);
    try {
      const res = await api.deaiRewrite(bookId, chapter, liveText?.trim() ? liveText : undefined);
      setRw(res);
      if (res.available === false) {
        setDeaiErr(res.reason || "本章还没有正文");
      } else {
        if (res.before) setDeai(res.before);
        if (res.after) setDeai(res.after); // 复检后的报告（含改写前/后两条历史）
      }
    } catch (e) {
      setDeaiErr(e instanceof Error ? e.message : "去AI味改写失败");
    } finally {
      setRwBusy(false);
    }
  }

  async function runDebug() {
    setDbgBusy(true);
    setDbgErr("");
    try {
      const res = await api.manuscriptAnnotations(bookId, chapter, liveText?.trim() ? liveText : undefined);
      setDbg(res);
    } catch (e) {
      setDbgErr(e instanceof Error ? e.message : "一致性捉虫失败");
    } finally {
      setDbgBusy(false);
    }
  }

  // 点正文旁注小标：切到捉虫页签并重跑一次（issue 序号以最新结果为准）
  useEffect(() => {
    if (focusIssueIdx == null) return;
    setTab("debug");
    void runDebug();
    // 只在定位目标变化或章节变化时触发；liveText 变动不重跑，避免打字时反复扫描
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusIssueIdx, chapter]);

  useEffect(() => {
    if (focusIssueIdx == null || tab !== "debug" || !dbg) return;
    const el = document.getElementById(`debug-issue-${focusIssueIdx}`);
    if (el) el.scrollIntoView({ block: "center" });
  }, [focusIssueIdx, dbg, tab]);

  function applyCandidate() {
    const next = rw?.candidate;
    if (!next) return;
    onApplyText?.(next);
    setApplied(true);
  }

  const deaiOn = tab === "deai";
  const debugOn = tab === "debug";
  const dbgIssues = dbg?.issues ?? dbg?.result ?? [];

  return (
    <>
      <div className="fixed inset-0 z-[68]" onClick={onClose} />
      <div
        className={`fixed right-4 top-[64px] z-[70] max-h-[calc(100vh-96px)] overflow-y-auto dlg p-3 ${
          deaiOn || debugOn ? "w-[440px]" : "w-[380px]"
        }`}
        role="dialog"
        aria-label={debugOn ? "一致性捉虫" : deaiOn ? "AI检测" : "文风检查"}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head !min-h-0 !pb-2 !shadow-none">
          <h3 className="dlg-title">{debugOn ? "一致性捉虫" : deaiOn ? "AI 检测" : "文风检查"}</h3>
          <span className="dlg-sub ml-2">
            第 {chapter} 章 {liveText?.trim() ? "· 查编辑区" : "· 查已保存正文"}
          </span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

        {/* 页签：同一个浮窗，不新增页面 */}
        <div className="mb-2 flex items-center gap-1 border-b border-line pb-1.5" role="tablist">
          <button
            role="tab"
            aria-selected={tab === "style"}
            onClick={() => setTab("style")}
            className={`rounded px-2 py-0.5 text-xs ${
              tab === "style" ? "bg-accent/10 font-medium text-accent" : "text-ink-3 hover:text-ink"
            }`}
          >
            文风检查
          </button>
          <button
            role="tab"
            aria-selected={deaiOn}
            onClick={() => setTab("deai")}
            className={`rounded px-2 py-0.5 text-xs ${
              deaiOn ? "bg-accent/10 font-medium text-accent" : "text-ink-3 hover:text-ink"
            }`}
          >
            AI 检测
          </button>
          <button
            role="tab"
            aria-selected={debugOn}
            onClick={() => setTab("debug")}
            className={`rounded px-2 py-0.5 text-xs ${
              debugOn ? "bg-accent/10 font-medium text-accent" : "text-ink-3 hover:text-ink"
            }`}
          >
            一致性捉虫
          </button>
        </div>

        {/* ================= 文风检查 ================= */}
        {tab === "style" && (
          <>
            {!r && (
              <p className="pb-2 text-xs text-ink-2">
                比四项：中位句长 / 短句占比 / 文白度 / 对白占比，外加第一人称与 AI 味词。
              </p>
            )}

            {r && !r.available && (
              <div className="mb-2 rounded border border-line bg-input px-2 py-1.5 text-xs text-ink-2">
                <p className="font-medium text-ink">检不了</p>
                <p className="pt-0.5">{r.reason || "原因未知"}</p>
                {r.can_seed_from_chapter && (
                  <button
                    onClick={() => void seedBaseline()}
                    disabled={busy}
                    className="btn-primary mt-2 !px-3 !py-1 !text-xs"
                  >
                    {busy ? "建基准中…" : "用本章建基准"}
                  </button>
                )}
              </div>
            )}

            {seeded && <p className="pb-1 text-2xs text-accent">{seeded}</p>}

            {r && r.available && (
              <>
                <p className="pb-1.5 text-xs">
                  {r.pass ? (
                    <span className="text-accent">文风一致：四项都没越过阈值</span>
                  ) : (
                    <span className="text-danger">发现 {r.issues?.length ?? 0} 处漂移</span>
                  )}
                  <span className="pl-1 text-2xs text-ink-3">
                    （{r.chars ?? 0} 字 · 来源 {r.source === "editor" ? "编辑区" : "磁盘"}）
                  </span>
                </p>

                <table className="w-full text-2xs">
                  <thead className="text-ink-3">
                    <tr>
                      <th className="py-0.5 text-left font-normal">指标</th>
                      <th className="text-right font-normal">基准</th>
                      <th className="text-right font-normal">本章</th>
                    </tr>
                  </thead>
                  <tbody>
                    {LABELS.map((l) => (
                      <tr key={l.key} className="border-t border-line/70">
                        <td className="py-0.5 text-ink-2">{l.name}</td>
                        <td className="text-right text-ink-3">{fmt(r.before?.[l.key], l.digits)}</td>
                        <td className="text-right text-ink">{fmt(r.after?.[l.key], l.digits)}</td>
                      </tr>
                    ))}
                    <tr className="border-t border-line/70">
                      <td className="py-0.5 text-ink-2">AI 味词</td>
                      <td className="text-right text-ink-3">{fmt(r.before?.ai_words, 0)}</td>
                      <td className="text-right text-ink">{fmt(r.after?.ai_words, 0)}</td>
                    </tr>
                  </tbody>
                </table>

                {!!r.issues?.length && (
                  <ul className="mt-1.5 max-h-[160px] space-y-1 overflow-y-auto">
                    {r.issues.map((i, idx) => (
                      <li key={idx} className="rounded border border-line px-2 py-1">
                        <p className="text-2xs font-medium text-danger">{i.kind}</p>
                        <p className="text-2xs text-ink-2">{i.detail}</p>
                        {i.hint && <p className="dlg-sub">→ {i.hint}</p>}
                      </li>
                    ))}
                  </ul>
                )}

                {r.note && <p className="pt-1.5 text-2xs text-ink-3">{r.note}</p>}
              </>
            )}

            {err && <p className="pb-1 text-2xs text-danger">{err}</p>}

            <div className="flex justify-end gap-2 pt-2">
              <button onClick={onClose} className="btn-quiet">
                关闭
              </button>
              <button onClick={() => void run()} disabled={busy} className="btn-primary">
                {busy ? "检查中…" : r ? "再查一次" : "开始检查"}
              </button>
            </div>
          </>
        )}

        {/* ================= AI 检测 ================= */}
        {deaiOn && (
          <>
            {!deai && (
              <p className="pb-2 text-xs text-ink-2">
                本地确定性扫描（不调模型、零 token）：AI 腔词表按段标红 + 评分四档 + 生机感三闸「死气指纹」。
                点「开始检测」出报告；点「去AI味并复检」出改写候选并自动复检对比。
              </p>
            )}

            {deai && deai.available === false && (
              <div className="mb-2 rounded border border-line bg-input px-2 py-1.5 text-xs text-ink-2">
                <p className="font-medium text-ink">检不了</p>
                <p className="pt-0.5">{deai.reason || "原因未知"}</p>
              </div>
            )}

            {deai && deai.available && (
              <>
                <div className="flex items-baseline gap-2 pb-1">
                  <span className={`text-xl font-semibold leading-none ${bandClass(deai.band_key)}`}>
                    {deai.score ?? "—"}
                  </span>
                  <span className={`text-xs font-medium ${bandClass(deai.band_key)}`}>{deai.band}</span>
                  <span className="text-2xs text-ink-3">
                    AI 腔指数 0–100 · {deai.chars ?? 0} 字 · 来源 {deai.source === "editor" ? "编辑区" : "磁盘"}
                  </span>
                </div>

                {deai.components && (
                  <p className="pb-1.5 text-2xs text-ink-2">
                    词表命中 {deai.components.hits} 次（{deai.components.word_density_per_k}/千字 →{" "}
                    {deai.components.word_score} 分） · 死气指纹 {deai.components.dead_hits}/
                    {deai.components.dead_total} · 量化违例 {deai.components.style_fails?.length ?? 0} 项
                  </p>
                )}

                {/* 红线标注：段落号 + 命中词 + 次数 + 修改建议 */}
                <p className="pb-0.5 text-2xs font-medium text-ink">红线段落（{deai.paragraphs?.length ?? 0}）</p>
                {deai.paragraphs && deai.paragraphs.length > 0 ? (
                  <ul className="mb-1.5 max-h-[150px] space-y-1 overflow-y-auto">
                    {deai.paragraphs.map((p) => (
                      <li key={p.idx} className="border-l-2 border-danger pl-1.5">
                        <p className="text-2xs">
                          <span className="font-medium text-danger">第 {p.idx} 段</span>{" "}
                          <span className="text-ink">
                            {p.words.map((w) => `${w.word}×${w.count}`).join("、")}
                          </span>
                        </p>
                        {p.excerpt && <p className="truncate text-2xs text-ink-3">{p.excerpt}</p>}
                        {p.fix && <p className="text-2xs text-ink-2">→ {p.fix}</p>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mb-1.5 text-2xs text-accent">词表零命中</p>
                )}

                {/* 死气指纹（生机感三闸共用词表） */}
                {deai.gates && (
                  <p className="pb-1 text-2xs text-ink-2">
                    生机感三闸：
                    {(["opening_alive", "dialogue_alive", "rhythm_alive"] as const).map((k, i) => {
                      const g = deai.gates?.[k];
                      const name = k === "opening_alive" ? "开场" : k === "dialogue_alive" ? "对白" : "节奏";
                      return (
                        <span key={k}>
                          {i > 0 && <span className="text-ink-3"> · </span>}
                          <span className={g?.pass ? "text-accent" : "text-danger"}>
                            {name}
                            {g?.pass ? "过" : "不过"}
                          </span>
                        </span>
                      );
                    })}
                  </p>
                )}

                {deai.dead_fingerprint && deai.dead_fingerprint.length > 0 && (
                  <ul className="mb-1.5 max-h-[150px] space-y-1 overflow-y-auto">
                    {deai.dead_fingerprint.map((d) => (
                      <li key={d.key} className="flex gap-1.5 text-2xs">
                        <span className={`shrink-0 ${d.hit ? "text-danger" : "text-ink-3"}`}>
                          {d.hit ? "命中" : "未中"}
                        </span>
                        <span className="min-w-0">
                          <span className={d.hit ? "text-ink" : "text-ink-3"}>{d.label}</span>
                          <span className="text-ink-3">：{d.detail}</span>
                          {d.hit && d.fix && <span className="block text-ink-2">→ {d.fix}</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}

                {/* 检测历史（时间倒序） */}
                {deai.history && deai.history.length > 0 && (
                  <div className="mb-1.5">
                    <p className="pb-0.5 text-2xs font-medium text-ink">检测历史（最新在前）</p>
                    <ul className="max-h-[78px] space-y-0.5 overflow-y-auto text-2xs text-ink-2">
                      {deai.history.slice(0, 6).map((h, i) => (
                        <li key={`${h.ts}-${i}`} className="flex items-center gap-2">
                          <span className="text-ink-3">{shortTs(h.ts)}</span>
                          <span className="text-ink">{h.score} 分</span>
                          <span>{h.band}</span>
                          <span className="truncate text-ink-3">
                            {h.via} · {h.source}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {deai.note && <p className="pb-1 text-2xs text-ink-3">{deai.note}</p>}
              </>
            )}

            {/* 复检闭环：改写前 → 改写后（同屏并排） */}
            {rw && rw.available !== false && rw.before_after && (
              <div className="mb-2 rounded border border-line bg-input px-2 py-1.5">
                <p className="pb-1 text-2xs font-medium text-ink">复检对比（改写前 → 改写后）</p>
                <div className="grid grid-cols-2 gap-2 text-2xs">
                  <div className="rounded border border-line bg-paper px-2 py-1">
                    <p className="text-ink-3">改写前</p>
                    <p className={`text-base font-semibold ${bandClass(rw.before?.band_key)}`}>
                      {rw.before_after.score_before} 分 · {rw.before_after.band_before}
                    </p>
                    <p className="text-ink-2">
                      词表 {rw.before_after.hits_before} 次 · 死气 {rw.before_after.dead_hits_before} · 红线{" "}
                      {rw.before_after.red_paragraphs_before} 段
                    </p>
                  </div>
                  <div className="rounded border border-line bg-paper px-2 py-1">
                    <p className="text-ink-3">改写后（自动复检）</p>
                    <p className={`text-base font-semibold ${bandClass(rw.after?.band_key)}`}>
                      {rw.before_after.score_after} 分 · {rw.before_after.band_after}
                    </p>
                    <p className="text-ink-2">
                      词表 {rw.before_after.hits_after} 次 · 死气 {rw.before_after.dead_hits_after} · 红线{" "}
                      {rw.before_after.red_paragraphs_after} 段
                    </p>
                  </div>
                </div>
                <p className="pt-1 text-2xs text-ink-2">
                  分数变化{" "}
                  <span className={rw.before_after.delta < 0 ? "text-accent" : "text-danger"}>
                    {rw.before_after.delta > 0 ? "+" : ""}
                    {rw.before_after.delta}
                  </span>
                  {rw.before_after.words_fixed.length > 0 && (
                    <span className="pl-2 text-ink-3">已消除：{rw.before_after.words_fixed.join("、")}</span>
                  )}
                  {rw.before_after.words_left.length > 0 && (
                    <span className="pl-2 text-ink-3">仍命中：{rw.before_after.words_left.join("、")}</span>
                  )}
                </p>
                {rw.candidate && (
                  <p className="mt-1 max-h-[64px] overflow-y-auto whitespace-pre-wrap border-t border-line pt-1 text-2xs text-ink-2">
                    {rw.candidate.slice(0, 260)}
                    {rw.candidate.length > 260 ? "…" : ""}
                  </p>
                )}
                <div className="flex items-center gap-2 pt-1.5">
                  <button
                    onClick={applyCandidate}
                    disabled={!rw.candidate || !onApplyText}
                    className="btn-primary !px-2.5 !py-0.5 !text-2xs"
                    title="把改写候选写进编辑区（不写盘，仍需人点保存）"
                  >
                    {applied ? "已写入编辑区（未保存）" : "采用改写（进编辑区）"}
                  </button>
                  <span className="text-2xs text-ink-3">{applied ? "改动未保存，请回正文点保存" : rw.note || "未改正文"}</span>
                </div>
              </div>
            )}

            {deaiErr && <p className="pb-1 text-2xs text-danger">{deaiErr}</p>}

            <div className="flex justify-end gap-2 pt-2">
              <button onClick={onClose} className="btn-quiet">
                关闭
              </button>
              <button
                onClick={() => void runRewrite()}
                disabled={deaiBusy || rwBusy}
                className="btn-quiet"
                title="去AI味改写（复用 AI 文本处理）→ 用同一个检测再跑一遍 → 同屏对比"
              >
                {rwBusy ? "改写复检中…" : "去AI味并复检"}
              </button>
              <button onClick={() => void runDeai()} disabled={deaiBusy || rwBusy} className="btn-primary">
                {deaiBusy ? "检测中…" : deai ? "再查一次" : "开始检测"}
              </button>
            </div>
          </>
        )}

        {/* ================= 一致性捉虫（阶段AK · C3） ================= */}
        {debugOn && (
          <>
            {!dbg && (
              <p className="pb-2 text-xs text-ink-2">
                本地确定性捉虫（零 token）：数字自洽 / 钱流权责 / 专名归属 / 复读句 + 跨场账本（时间光照 / 角色状态 / 身份标签 / 招牌动作 / 结尾套话）+ 跨章复读（只比上一章，口头禅/口号只统计不报错）。
                全是 P2 提示——只标出来给人改，不阻断采纳、不写正文。
              </p>
            )}

            {dbg && dbg.available === false && (
              <div className="mb-2 rounded border border-line bg-input px-2 py-1.5 text-xs text-ink-2">
                <p className="font-medium text-ink">检不了</p>
                <p className="pt-0.5">{dbg.reason || "正文为空"}</p>
              </div>
            )}

            {dbg && dbg.available !== false && (
              <>
                <p className="pb-1.5 text-xs">
                  {dbgIssues.length > 0 ? (
                    <span className="font-medium text-ink">发现 {dbgIssues.length} 条提示（P2 · 不阻断）</span>
                  ) : (
                    <span className="text-accent">自动旁注没抓到明显问题（仍需人眼终审）</span>
                  )}
                  <span className="pl-1 text-2xs text-ink-3">
                    （{dbg.chars ?? 0} 字 · 来源 {dbg.source === "editor" ? "编辑区" : "磁盘"}）
                  </span>
                </p>

                {dbg.counts && (
                  <div className="pb-1.5 text-2xs text-ink-2">
                    <p>
                      {DEBUG_KIND_LABELS.map((k) => (
                        <span key={k.key}>
                          <span className="text-ink-3">{k.label} </span>
                          <span className={dbg.counts?.[k.key] ? "text-danger" : "text-ink"}>
                            {dbg.counts?.[k.key] ?? 0}
                          </span>
                          <span className="text-ink-3">　</span>
                        </span>
                      ))}
                    </p>
                    <p>
                      <span className="text-ink-3">账本 </span>
                      {DEBUG_AO_LABELS.map((k) => (
                        <span key={k.key}>
                          <span className="text-ink-3">{k.label} </span>
                          <span className={dbg.counts?.[k.key] ? "text-danger" : "text-ink"}>
                            {dbg.counts?.[k.key] ?? 0}
                          </span>
                          <span className="text-ink-3">　</span>
                        </span>
                      ))}
                    </p>
                    <p>
                      {DEBUG_AY_LABELS.map((k) => (
                        <span key={k.key}>
                          <span className="text-ink-3">{k.label} </span>
                          <span className={dbg.counts?.[k.key] ? "text-danger" : "text-ink"}>
                            {dbg.counts?.[k.key] ?? 0}
                          </span>
                          <span className="text-ink-3">　</span>
                        </span>
                      ))}
                    </p>
                  </div>
                )}

                {dbgIssues.length > 0 ? (
                  <ul className="mb-1.5 max-h-[260px] space-y-1 overflow-y-auto">
                    {dbgIssues.map((i, idx) => (
                      <li
                        key={idx}
                        id={`debug-issue-${idx}`}
                        className="rounded border border-line px-2 py-1"
                        style={focusIssueIdx === idx
                          ? { borderColor: "rgb(164 67 80 / 0.65)", background: "rgb(246 232 233 / 0.55)" }
                          : undefined}
                      >
                        <p className="text-2xs font-medium text-ink">
                          <span className="text-ink-3">P2 · {i.source === "cross_scene_ledger" ? "AO 账本" : i.source === "cross_chapter_repeat" ? "跨章复读" : "AK 捉虫"} · </span>
                          {i.kind}
                        </p>
                        <p className="text-2xs text-ink-2">{i.detail}</p>
                        {i.quotes?.length > 0 && (
                          <div className="mt-0.5 space-y-0.5 border-l-2 border-line pl-1.5">
                            {i.quotes.map((q, qi) => (
                              <p key={qi} className="text-2xs text-ink-3">
                                「{q}」
                              </p>
                            ))}
                          </div>
                        )}
                        {i.hint && <p className="dlg-sub">→ {i.hint}</p>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mb-1.5 text-2xs text-accent">没有数字打架、钱流倒挂、专名串台、整句复读或跨场账本冲突</p>
                )}

                {dbg.note && <p className="pb-1 text-2xs text-ink-3">{dbg.note}</p>}
              </>
            )}

            {dbgErr && <p className="pb-1 text-2xs text-danger">{dbgErr}</p>}

            <div className="flex justify-end gap-2 pt-2">
              <button onClick={onClose} className="btn-quiet">
                关闭
              </button>
              <button onClick={() => void runDebug()} disabled={dbgBusy} className="btn-primary">
                {dbgBusy ? "捉虫中…" : dbg ? "再查一次" : "开始捉虫"}
              </button>
            </div>
          </>
        )}
      </div>
    </>
  );
}