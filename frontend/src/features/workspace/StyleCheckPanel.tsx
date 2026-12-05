import { useState } from "react";
import { api } from "@/api/client";
import type { StyleCheckFingerprint, StyleCheckResult } from "@/api/types";

import { EscToClose } from "@/components/ui/EscToClose";
import { IconClose } from "@/components/icons";
/**
 * 文风检查面板（P0-4）。
 *
 * 判据不是新造的：直接用 engine/gates/style_guard.py 的指纹
 * （中位句长 / 短句占比 / 文白度 / 对白占比 + 视角 + AI 味词），
 * 比「本章正文」和「这本书的文风基准」。
 *
 * 三态必须分清：通过 / 有漂移 / 检不了（没基准或闸门挂了）。
 * 「检不了」不能画成绿色通过——这是踩过的坑（机检说谎）。
 */

const LABELS: { key: keyof StyleCheckFingerprint; name: string; unit?: string; digits: number }[] = [
  { key: "sent_mean", name: "中位句长", unit: "字", digits: 1 },
  { key: "short_ratio", name: "短句占比", digits: 3 },
  { key: "wenbai", name: "文白度", digits: 3 },
  { key: "dialogue_ratio", name: "对白占比", digits: 3 },
];

function fmt(v: number | undefined, digits: number): string {
  return typeof v === "number" ? v.toFixed(digits) : "—";
}

export function StyleCheckPanel({
  bookId,
  chapter,
  liveText,
  onClose,
}: {
  bookId: string;
  chapter: number;
  /** 编辑区当前内容（未保存也能查）；为空则后端读磁盘 */
  liveText?: string;
  onClose: () => void;
}) {
  const [r, setR] = useState<StyleCheckResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [seeded, setSeeded] = useState("");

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

  return (
    <>
      <div className="fixed inset-0 z-[68]" onClick={onClose} />
      <div
        className="fixed right-4 top-[64px] z-[70] w-[380px] dlg p-3"
        role="dialog"
        aria-label="文风检查"
      >
        <EscToClose onClose={onClose} />
        <div className="dlg-head !min-h-0 !pb-2 !shadow-none">
          <h3 className="dlg-title">文风检查</h3>
          <span className="dlg-sub ml-2">
            第 {chapter} 章 {liveText?.trim() ? "· 查编辑区" : "· 查已保存正文"}
          </span>
          <button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">
            <IconClose size={15} />
          </button>
        </div>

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
      </div>
    </>
  );
}
