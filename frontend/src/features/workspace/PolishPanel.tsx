import { useEffect, useMemo, useState } from "react";

/**
 * 写作治理面板（P2 落实）：一键网文排版 / 节奏分析 / 投稿合规。
 *
 * 三条原则：
 * 1. 全部是本地确定性计算，不调 AI、不改文件；「应用」只改编辑区，保存仍要人点。
 * 2. 判据写死在代码里，可复现（不靠模型自觉）。
 * 3. 只提示，不阻断 —— 合规是「投稿前自查」，不是发布闸门。
 */

type Tab = "format" | "rhythm" | "compliance";

const CN = "\\u4e00-\\u9fa5";

/** 网文排版：去行首尾空白、合并连续空行、把「中文语境里的半角标点」换成全角。 */
export function formatWebNovel(src: string): { text: string; changes: number } {
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  const out: string[] = [];
  let blank = 0;
  let changes = 0;

  for (const raw of lines) {
    let line = raw.replace(/[ \t]+$/g, "").replace(/^[ \t]+/g, "");
    // URL 行不碰标点
    if (!/https?:\/\//.test(line)) {
      line = line
        .replace(new RegExp(`([${CN}])\\s*,\\s*(?=[${CN}])`, "g"), "$1，")
        .replace(new RegExp(`([${CN}])\\s*\\.\\s*(?=[${CN}])`, "g"), "$1。")
        .replace(new RegExp(`([${CN}])\\s*!\\s*(?=[${CN}“"」』])`, "g"), "$1！")
        .replace(new RegExp(`([${CN}])\\s*\\?\\s*(?=[${CN}“"」』])`, "g"), "$1？")
        .replace(new RegExp(`([${CN}])\\s*;\\s*(?=[${CN}])`, "g"), "$1；")
        .replace(new RegExp(`([${CN}])\\s*:\\s*(?=[${CN}])`, "g"), "$1：")
        .replace(/\.{3,}/g, "……");
    }
    if (line === "") {
      blank++;
      if (blank > 1) {
        changes++;
        continue;
      }
    } else {
      blank = 0;
    }
    if (line !== raw) changes++;
    out.push(line);
  }
  return { text: out.join("\n").trim(), changes };
}

export type Rhythm = {
  chars: number;
  paras: number;
  avgPara: number;
  longestPara: number;
  sentences: number;
  avgSentence: number;
  shortRatio: number;
  dialogueRatio: number;
  paraLens: number[];
  verdict: string[];
};

export function analyzeRhythm(src: string): Rhythm {
  const paras = src
    .replace(/\r\n/g, "\n")
    .split(/\n+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const chars = src.replace(/\s/g, "").length;
  const paraLens = paras.map((p) => p.replace(/\s/g, "").length);
  const longestPara = paraLens.reduce((a, b) => Math.max(a, b), 0);
  const sentences = src
    .split(/[。！？…]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const sentLens = sentences.map((s) => s.replace(/\s/g, "").length).filter((n) => n > 0);
  const avgSentence = sentLens.length
    ? Math.round(sentLens.reduce((a, b) => a + b, 0) / sentLens.length)
    : 0;
  const shortRatio = sentLens.length
    ? sentLens.filter((n) => n < 12).length / sentLens.length
    : 0;
  const dialogueRatio = paras.length
    ? paras.filter((p) => /^[“"「『]/.test(p)).length / paras.length
    : 0;
  const avgPara = paraLens.length
    ? Math.round(paraLens.reduce((a, b) => a + b, 0) / paraLens.length)
    : 0;

  const verdict: string[] = [];
  if (!paras.length) verdict.push("本章还是空的，没有可分析的正文。");
  else {
    if (avgPara > 220) verdict.push(`平均段长 ${avgPara} 字偏闷：网文手机阅读一段 60–150 字更顺，建议在动作/情绪转折处断段。`);
    else if (avgPara < 55) verdict.push(`平均段长 ${avgPara} 字偏碎：连续短段会显得电报体，合并同类动作。`);
    else verdict.push(`平均段长 ${avgPara} 字，在舒适区（60–150）。`);
    if (avgSentence > 34) verdict.push(`平均句长 ${avgSentence} 字偏长，读者要回读；拆成两到三个短句。`);
    else if (shortRatio > 0.6) verdict.push(`短句占比 ${(shortRatio * 100).toFixed(0)}%，节奏偏跳，补一两句承接。`);
    else verdict.push(`平均句长 ${avgSentence} 字、短句 ${(shortRatio * 100).toFixed(0)}%，节奏正常。`);
    if (dialogueRatio > 0.55) verdict.push(`对白行占 ${(dialogueRatio * 100).toFixed(0)}%，接近剧本；穿插动作与心理。`);
    else if (dialogueRatio < 0.08 && chars > 1200) verdict.push(`对白行只占 ${(dialogueRatio * 100).toFixed(0)}%，整章少气口，加一段对话。`);
    if (longestPara > 420) verdict.push(`最长一段 ${longestPara} 字，手机屏一屏放不下，拆段。`);
  }
  return { chars, paras: paras.length, avgPara, longestPara, sentences: sentences.length, avgSentence, shortRatio, dialogueRatio, paraLens, verdict };
}

export type Check = { ok: boolean; label: string; detail: string };

export function checkCompliance(src: string, title: string): Check[] {
  const chars = src.replace(/\s/g, "").length;
  const paras = src.split(/\n+/).filter((s) => s.trim() !== "");
  const checks: Check[] = [];

  checks.push({
    ok: chars >= 1500,
    label: "本章字数 ≥ 1500",
    detail: `当前 ${chars} 字${chars < 1500 ? "；多数平台单章下限 1500–2000，太短会被判低质" : ""}`,
  });
  checks.push({
    ok: title.trim().length > 0 && title.trim().length <= 30,
    label: "章节标题 1–30 字",
    detail: title.trim() ? `当前 ${title.trim().length} 字` : "标题为空",
  });
  const adWords = ["http", "www.", "微信", "公众号", "二维码", "QQ群", "加群"];
  const adHit = adWords.filter((w) => src.toLowerCase().includes(w.toLowerCase()));
  checks.push({
    ok: adHit.length === 0,
    label: "无站外导流 / 联系方式",
    detail: adHit.length ? `命中：${adHit.join("、")}` : "未命中 http / 微信 / 公众号 / 二维码 / 加群",
  });
  const voteWords = ["求收藏", "求推荐", "求月票", "求订阅", "加更", "打赏"];
  const voteHit = voteWords.filter((w) => src.includes(w));
  checks.push({
    ok: voteHit.length === 0,
    label: "正文不夹求票话术",
    detail: voteHit.length ? `命中：${voteHit.join("、")}（应放作者的话，不进正文）` : "未命中",
  });
  let maxBlank = 0;
  let run = 0;
  for (const line of src.replace(/\r\n/g, "\n").split("\n")) {
    if (line.trim() === "") {
      run++;
      maxBlank = Math.max(maxBlank, run);
    } else run = 0;
  }
  checks.push({
    ok: maxBlank <= 1,
    label: "无连续空行",
    detail: maxBlank > 1 ? `出现 ${maxBlank} 个连续空行（平台排版会吞段）` : "段间单空行",
  });
  const todoHit = ["TODO", "TBD", "待补", "此处省略", "XX"].filter((w) => src.includes(w));
  checks.push({
    ok: todoHit.length === 0,
    label: "无占位符",
    detail: todoHit.length ? `命中：${todoHit.join("、")}` : "未命中 TODO / TBD / 待补",
  });
  checks.push({
    ok: paras.length > 0,
    label: "有正文段落",
    detail: `当前 ${paras.length} 段`,
  });
  return checks;
}

export function PolishPanel({
  tab,
  onTab,
  text,
  title,
  onApply,
  onClose,
}: {
  tab: Tab;
  onTab: (t: Tab) => void;
  text: string;
  title: string;
  onApply: (next: string) => void;
  onClose: () => void;
}) {
  const [applied, setApplied] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const formatted = useMemo(() => formatWebNovel(text), [text]);
  const rhythm = useMemo(() => analyzeRhythm(text), [text]);
  const checks = useMemo(() => checkCompliance(text, title), [text, title]);

  const tabs: [Tab, string][] = [
    ["format", "一键排版"],
    ["rhythm", "节奏分析"],
    ["compliance", "投稿合规"],
  ];

  return (
    <div className="fixed inset-0 z-[62] flex items-center justify-center bg-ink/15" onClick={onClose}>
      <div
        className="flex w-[min(560px,calc(100vw-24px))] flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="写作治理"
        style={{
          maxHeight: "min(660px,86vh)",
          borderRadius: "14px 14px 6px 6px",
          background: "rgb(250 247 241 / 0.96)",
          backdropFilter: "blur(16px)",
          WebkitBackdropFilter: "blur(16px)",
          boxShadow: "0 18px 48px rgba(51,52,56,0.14), inset 0 1px 0 rgba(255,255,255,0.9)",
        }}
      >
        <div className="flex items-center gap-1 px-4 pt-3">
          <h3 className="mr-2 font-serif text-[15px] font-semibold text-ink">写作治理</h3>
          {tabs.map(([k, label]) => (
            <button
              key={k}
              onClick={() => { onTab(k); setApplied(false); }}
              className={
                "rounded-full px-3 py-1 text-[12px] transition-colors " +
                (tab === k ? "bg-active font-medium text-accent" : "text-ink-2 hover:bg-line/60")
              }
            >
              {label}
            </button>
          ))}
          <button className="ml-auto text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">✕</button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4 pt-3">
          {tab === "format" && (
            <div className="space-y-3">
              <p className="text-xs leading-relaxed text-ink-2">
                只做机械整理：去行首尾空白、合并连续空行、中文语境的半角标点换全角、省略号统一「……」。
                不动句子内容，不改剧情。应用后仍需你点保存。
              </p>
              <div className="flex items-center gap-2 text-xs">
                <span className="rounded bg-line/50 px-2 py-0.5 text-ink-2">
                  预计改动 {formatted.changes} 处
                </span>
                <span className="rounded bg-line/50 px-2 py-0.5 text-ink-2">
                  字数 {formatted.text.replace(/\s/g, "").length}
                </span>
              </div>
              <div className="max-h-[300px] overflow-y-auto whitespace-pre-wrap rounded-md bg-white/60 p-3 font-serif text-[13px] leading-[1.9] text-ink">
                {formatted.text || "（空）"}
              </div>
              <div className="flex items-center gap-2">
                <button
                  className="h-7 rounded-full px-4 text-[12px] text-white disabled:opacity-40"
                  style={{ background: "rgb(52 84 71)", boxShadow: "inset 0 1px 0 rgba(255,255,255,.18)" }}
                  disabled={applied || formatted.changes === 0}
                  onClick={() => { onApply(formatted.text); setApplied(true); }}
                >
                  {applied ? "已应用到编辑区" : "应用到编辑区"}
                </button>
                <span className="text-2xs text-ink-3">应用只改编辑区，不写文件</span>
              </div>
            </div>
          )}

          {tab === "rhythm" && (
            <div className="space-y-3">
              <div className="grid grid-cols-3 gap-2 text-center">
                {[
                  ["字数", rhythm.chars.toLocaleString()],
                  ["段落", String(rhythm.paras)],
                  ["平均段长", `${rhythm.avgPara}`],
                  ["平均句长", `${rhythm.avgSentence}`],
                  ["短句占比", `${(rhythm.shortRatio * 100).toFixed(0)}%`],
                  ["对白行占比", `${(rhythm.dialogueRatio * 100).toFixed(0)}%`],
                ].map(([k, v]) => (
                  <div key={k} className="rounded-md bg-white/55 px-2 py-2" style={{ boxShadow: "inset 0 1px 0 rgba(255,255,255,.8)" }}>
                    <div className="text-[15px] font-semibold text-ink">{v}</div>
                    <div className="text-2xs text-ink-3">{k}</div>
                  </div>
                ))}
              </div>
              <div>
                <p className="mb-1 text-2xs text-ink-3">段落长度分布（前 24 段，上限 400 字）</p>
                <div className="flex h-[76px] items-end gap-[3px] rounded-md bg-white/45 px-2 pb-1 pt-2">
                  {rhythm.paraLens.slice(0, 24).map((n, i) => (
                    <div
                      key={i}
                      title={`第 ${i + 1} 段：${n} 字`}
                      className="flex-1 rounded-t-[2px]"
                      style={{
                        height: `${Math.max(3, Math.min(100, (n / 400) * 100))}%`,
                        background: n > 300 ? "rgb(176 96 76 / 0.65)" : "rgb(70 99 86 / 0.55)",
                      }}
                    />
                  ))}
                  {!rhythm.paraLens.length && <span className="text-2xs text-ink-3">（空）</span>}
                </div>
              </div>
              <ul className="space-y-1">
                {rhythm.verdict.map((v) => (
                  <li key={v} className="flex gap-2 text-xs leading-relaxed text-ink-2">
                    <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-accent/70" />
                    {v}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {tab === "compliance" && (
            <div className="space-y-2">
              <p className="text-xs leading-relaxed text-ink-2">
                投稿前自查：只做规则提示，不阻断保存与发布。判据写死在代码里，换机器结果一致。
              </p>
              {checks.map((c) => (
                <div key={c.label} className="flex items-start gap-2 rounded-md bg-white/55 px-3 py-2">
                  <span
                    className="mt-[2px] inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] text-white"
                    style={{ background: c.ok ? "rgb(70 99 86)" : "rgb(176 96 76)" }}
                  >
                    {c.ok ? "✓" : "!"}
                  </span>
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-ink">{c.label}</div>
                    <div className="text-2xs leading-relaxed text-ink-3">{c.detail}</div>
                  </div>
                </div>
              ))}
              <p className="pt-1 text-2xs text-ink-3">
                通过 {checks.filter((c) => c.ok).length} / {checks.length} 项
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
