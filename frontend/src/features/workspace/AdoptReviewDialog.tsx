import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type {
  ConfirmedFact,
  FinalReviewChecks,
  ManuscriptAnnotationsResult,
} from "@/api/types";

import { EscToClose } from "@/components/ui/EscToClose";

const FINAL_ITEMS: {
  key: keyof FinalReviewChecks;
  label: string;
  desc: string;
}[] = [
  {
    key: "character_state",
    label: "人物生死 / 状态",
    desc: "有没有「死了的人又出现」「在押却直接回家」「亲属/伤口状态前后矛盾」？",
  },
  {
    key: "causal_logic",
    label: "关键因果翻转",
    desc: "线索和证据真的用上了吗？判决 / 结局是否与前面的铺垫一致，有没有发现破绽却弃用？",
  },
  {
    key: "physical_common_sense",
    label: "物理常识",
    desc: "车辙深浅、光线方向、时间跨度、数字、方位有没有反常识？",
  },
  {
    key: "villain_exit",
    label: "反派退场",
    desc: "冲突是不是解决得太快？反派有没有突然降智、拔刀后一句就放人？",
  },
];

const EMPTY_CHECKS: FinalReviewChecks = {
  character_state: false,
  causal_logic: false,
  physical_common_sense: false,
  villain_exit: false,
};

/**
 * 责编终审对话框（阶段AU · C3）：采纳草稿前的固定确认步骤。
 *
 * - 上半区「自动旁注」：只读展示 P2 机检提示，和下面的「人眼兜底」分区；
 * - 下半区「终审必查」：4 条固定勾选，不强制阻断采纳，勾选结果随采纳请求写入草稿 meta 留痕；
 * - 采纳仍复用既有 human_ok 闸口，不另建一套审批流。
 */
export function AdoptReviewDialog({
  bookId,
  name,
  chapter,
  onClose,
  onConfirm,
}: {
  bookId: string;
  name: string;
  chapter?: number | null;
  onClose: () => void;
  onConfirm: (checks: FinalReviewChecks, confirmedFacts?: ConfirmedFact[]) => Promise<boolean>;
}) {
  const [checks, setChecks] = useState<FinalReviewChecks>(EMPTY_CHECKS);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [auto, setAuto] = useState<ManuscriptAnnotationsResult | null>(null);
  const [autoLoading, setAutoLoading] = useState(true);
  const [autoErr, setAutoErr] = useState("");
  const [facts, setFacts] = useState<ConfirmedFact[]>([]);
  const [factsSelected, setFactsSelected] = useState<boolean[]>([]);
  const [factsAvailable, setFactsAvailable] = useState(false);
  const [factsLoading, setFactsLoading] = useState(true);
  const [factsErr, setFactsErr] = useState("");
  const [factsReason, setFactsReason] = useState("");

  useEffect(() => {
    let alive = true;
    setAutoLoading(true);
    setAutoErr("");
    api.draftAnnotations(bookId, name)
      .then((res) => {
        if (alive) setAuto(res);
      })
      .catch((e) => {
        if (alive) setAutoErr(e instanceof Error ? e.message : "自动旁注读取失败");
      })
      .finally(() => {
        if (alive) setAutoLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [bookId, name]);

  useEffect(() => {
    let alive = true;
    setFactsLoading(true);
    setFactsErr("");
    setFactsReason("");
    setFacts([]);
    setFactsSelected([]);
    setFactsAvailable(false);
    if (chapter == null) {
      setFactsLoading(false);
      setFactsReason("缺少章号，跳过硬事实卡");
      return () => {
        alive = false;
      };
    }
    api.draftConfirmedFactsProposal(bookId, chapter, name)
      .then((res) => {
        if (!alive) return;
        const items = res.items ?? [];
        if (res.available === false) {
          setFactsReason(res.reason || "本章还没有正文，跳过硬事实卡");
          return;
        }
        setFacts(items);
        setFactsSelected(items.map(() => true));
        setFactsAvailable(true);
      })
      .catch((e) => {
        if (alive) setFactsErr(e instanceof Error ? e.message : "硬事实卡候选读取失败");
      })
      .finally(() => {
        if (alive) setFactsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [bookId, chapter, name]);

  const checkedCount = FINAL_ITEMS.filter((it) => checks[it.key]).length;
  const autoIssues = auto?.issues ?? auto?.result ?? [];
  const locatedCount = (auto?.annotations ?? []).filter((a) => a.located !== false).length;
  const factsChecked = factsSelected.filter(Boolean).length;

  async function confirm() {
    if (busy) return;
    setBusy(true);
    setErr("");
    try {
      const chosen = factsAvailable ? facts.filter((_, idx) => factsSelected[idx]) : undefined;
      const ok = await onConfirm(checks, chosen);
      if (ok) onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "采纳失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[84] flex items-center justify-center bg-black/25 p-4" onClick={() => !busy && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="责编终审"
        className="dlg max-h-[86vh] w-full max-w-[560px] overflow-y-auto p-4"
        onClick={(e) => e.stopPropagation()}
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head !min-h-0 !pb-2 !shadow-none">
          <h3 className="dlg-title">责编终审</h3>
          <span className="dlg-sub ml-2">
            {chapter != null ? `第 ${chapter} 章 · ` : ""}
            {name}
          </span>
        </div>

        <section aria-label="自动旁注（P2）">
          <p className="text-xs font-medium text-ink">自动旁注（P2 · 机检定位）</p>
          <p className="pt-0.5 text-2xs text-ink-3">
            位置/道具瞬移等由机检标出，只作定位器，不自动修改正文，也不代表定稿通过。
          </p>
          {autoLoading && <p className="pt-1.5 text-2xs text-ink-3">正在读自动旁注…</p>}
          {autoErr && <p className="pt-1.5 text-2xs text-danger">{autoErr}</p>}
          {!autoLoading && !autoErr && auto && auto.available === false && (
            <p className="pt-1.5 text-2xs text-ink-2">{auto.reason || "草稿没有正文，跳过自动旁注"}</p>
          )}
          {!autoLoading && !autoErr && auto && auto.available !== false && (
            <>
              <p className="pt-1.5 text-2xs text-ink-2">
                共 <span className={autoIssues.length > 0 ? "font-medium text-danger" : "text-accent"}>{autoIssues.length}</span> 条提示
                {locatedCount > 0 ? `，其中 ${locatedCount} 处已定位到正文` : ""}
              </p>
              {autoIssues.length > 0 ? (
                <ul className="mt-1.5 max-h-[120px] space-y-1 overflow-y-auto border-l-2 border-line pl-2">
                  {autoIssues.slice(0, 6).map((it, idx) => (
                    <li key={idx} className="text-2xs leading-relaxed text-ink-2">
                      <span className="font-medium text-ink">{it.kind}</span>
                      <span className="text-ink-3">：</span>
                      {it.detail}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="pt-1 text-2xs text-accent">自动旁注没抓到明显问题（仍需人眼读完 4 条终审）。</p>
              )}
              {autoIssues.length > 6 && (
                <p className="pt-1 text-2xs text-ink-3">另有 {autoIssues.length - 6} 条，可在「一致性捉虫」面板看全量。</p>
              )}
            </>
          )}
        </section>

        <section className="mt-3 border-t border-line pt-3" aria-label="硬事实卡（可勾选确认）">
          <p className="text-xs font-medium text-ink">硬事实卡（可勾选确认）</p>
          <p className="pt-0.5 text-2xs text-ink-3">
            从本章正文/档案抽出的硬事实候选，默认全选；取消不实的项。确认后会写入 canon/confirmed_facts.json，
            下一章 onebrain 会强注入这些已确认事实。不勾选/不确认的不会落盘。
          </p>
          {factsLoading && <p className="pt-1.5 text-2xs text-ink-3">正在抽取硬事实候选…</p>}
          {factsErr && <p className="pt-1.5 text-2xs text-danger">{factsErr}</p>}
          {!factsLoading && !factsErr && !factsAvailable && factsReason && (
            <p className="pt-1.5 text-2xs text-ink-2">{factsReason}</p>
          )}
          {!factsLoading && !factsErr && factsAvailable && (
            <>
              <p className="pt-1.5 text-2xs text-ink-2">
                共 {facts.length} 条候选，已选 <span className="font-medium text-ink">{factsChecked}</span> / {facts.length}
              </p>
              {facts.length > 0 ? (
                <ul className="mt-1.5 max-h-[150px] space-y-1 overflow-y-auto border-l-2 border-line pl-2">
                  {facts.map((it, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        checked={!!factsSelected[idx]}
                        onChange={(e) =>
                          setFactsSelected((prev) => prev.map((v, i) => (i === idx ? e.target.checked : v)))
                        }
                        disabled={busy}
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--accent)]"
                      />
                      <span className="min-w-0 text-2xs leading-relaxed text-ink-2">
                        <span className="mr-1 text-ink-3">{it.key}</span>
                        {it.text}
                        {it.source && <span className="block text-ink-3">来源：{it.source}</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="pt-1 text-2xs text-ink-3">本章没有抽到可追溯的硬事实候选（不写盘）。</p>
              )}
            </>
          )}
        </section>

        <section className="mt-3 border-t border-line pt-3" aria-label="终审必查（人眼兜底）">
          <p className="text-xs font-medium text-ink">终审必查（人眼兜底）</p>
          <p className="pt-0.5 text-2xs text-ink-3">
            只勾你确实核对过的项；不强制全勾，但勾选结果会写进草稿留痕，方便回溯。已勾 {checkedCount} / 4。
          </p>
          <div className="mt-2 space-y-2">
            {FINAL_ITEMS.map((it) => (
              <label key={it.key} className="flex cursor-pointer items-start gap-2">
                <input
                  type="checkbox"
                  checked={checks[it.key]}
                  onChange={(e) => setChecks((prev) => ({ ...prev, [it.key]: e.target.checked }))}
                  disabled={busy}
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--accent)]"
                />
                <span className="min-w-0">
                  <span className="block text-xs font-medium text-ink">{it.label}</span>
                  <span className="block text-2xs leading-relaxed text-ink-3">{it.desc}</span>
                </span>
              </label>
            ))}
          </div>
          {checkedCount < 4 && (
            <p className="pt-2 text-2xs text-ink-3">还有 {4 - checkedCount} 条未勾选。可以直接采纳，但未勾项不会记为已查。</p>
          )}
        </section>

        {err && <p className="pt-2 text-2xs text-danger">{err}</p>}

        <div className="mt-3 flex justify-end gap-2 border-t border-line pt-3">
          <button onClick={onClose} disabled={busy} className="btn-quiet">
            取消
          </button>
          <button onClick={() => void confirm()} disabled={busy} className="btn-primary">
            {busy ? "采纳中…" : "确认采纳"}
          </button>
        </div>
      </div>
    </div>
  );
}