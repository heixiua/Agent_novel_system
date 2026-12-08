/**
 * 去AI味逐句对照：把原文/候选按「段落 → 句子」对齐，只暴露有差异的句子。
 *
 * 不做字符级 diff：整章 2k–6k 字，字符级 LCS 在 WebView 里会卡；
 * 这里按段落和句子序号对齐，给作者一眼能看懂的「这句原文 / 这句候选」。
 * 候选与原文句子数不一致时，多出的句子按新增/删除处理。
 */

export type TextDiffBlock = {
  id: number;
  original: string;
  candidate: string;
  origStart: number;
  origEnd: number;
  candStart: number;
  candEnd: number;
};

type Span = { start: number; end: number; text: string };

function norm(value: string) {
  return value.replace(/\s+/g, " ").trim();
}

/** 空行分段；段落内保留单换行，交给句子切分。 */
function paragraphSpans(text: string): Span[] {
  const spans: Span[] = [];
  const re = /\n[ \t]*\n/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = re.exec(text))) {
    if (match.index > last) {
      spans.push({ start: last, end: match.index, text: text.slice(last, match.index) });
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) {
    spans.push({ start: last, end: text.length, text: text.slice(last) });
  }
  return spans.length ? spans : [{ start: 0, end: text.length, text }];
}

/** 句末标点/换行切句；保留原字符，方便按区间回填。 */
function sentenceSpans(text: string, base: number): Span[] {
  const re = /[^。！？!?…\n]+(?:[。！？!?…]+[”’"'』」】）)]*)?|\n+/g;
  const spans: Span[] = [];
  let match: RegExpExecArray | null;
  while ((match = re.exec(text))) {
    if (!match[0]) continue;
    spans.push({
      start: base + match.index,
      end: base + match.index + match[0].length,
      text: match[0],
    });
  }
  return spans.length ? spans : [{ start: base, end: base + text.length, text }];
}

/** 句级 LCS：删除一句时不会把下一句错配成替换。 */
function lcsMatches(left: string[], right: string[]): Array<[number, number]> {
  const dp = Array.from({ length: left.length + 1 }, () => new Array<number>(right.length + 1).fill(0));
  for (let i = 1; i <= left.length; i++) {
    for (let j = 1; j <= right.length; j++) {
      dp[i][j] = left[i - 1] === right[j - 1]
        ? dp[i - 1][j - 1] + 1
        : Math.max(dp[i - 1][j], dp[i][j - 1]);
    }
  }
  const matches: Array<[number, number]> = [];
  let i = left.length;
  let j = right.length;
  while (i > 0 && j > 0) {
    if (left[i - 1] === right[j - 1]) {
      matches.push([i - 1, j - 1]);
      i--;
      j--;
    } else if (dp[i - 1][j] >= dp[i][j - 1]) {
      i--;
    } else {
      j--;
    }
  }
  return matches.reverse();
}

export function buildTextDiffBlocks(original: string, candidate: string): TextDiffBlock[] {
  if (!original.trim() || !candidate.trim() || original === candidate) return [];
  const origParas = paragraphSpans(original);
  const candParas = paragraphSpans(candidate);
  const blocks: TextDiffBlock[] = [];
  let id = 1;

  const push = (block: Omit<TextDiffBlock, "id">) => {
    if (!block.original.trim() && !block.candidate.trim()) return;
    blocks.push({ id: id++, ...block });
  };

  const count = Math.max(origParas.length, candParas.length);
  for (let i = 0; i < count; i++) {
    const op = origParas[i];
    const cp = candParas[i];

    if (op && cp && norm(op.text) === norm(cp.text)) continue;

    // 整段新增/删除，不再拆句；否则句子序号对齐。
    if (!op && cp) {
      push({
        original: "",
        candidate: cp.text,
        origStart: original.length,
        origEnd: original.length,
        candStart: cp.start,
        candEnd: cp.end,
      });
      continue;
    }
    if (op && !cp) {
      push({
        original: op.text,
        candidate: "",
        origStart: op.start,
        origEnd: op.end,
        candStart: candidate.length,
        candEnd: candidate.length,
      });
      continue;
    }
    if (!op || !cp) continue;

    const os = sentenceSpans(op.text, op.start);
    const cs = sentenceSpans(cp.text, cp.start);
    const matches = lcsMatches(os.map((span) => norm(span.text)), cs.map((span) => norm(span.text)));
    let oi = 0;
    let ci = 0;

    const pushChanged = (oEnd: number, cEnd: number) => {
      const oa = os.slice(oi, oEnd);
      const ca = cs.slice(ci, cEnd);
      const changed = Math.max(oa.length, ca.length);
      for (let j = 0; j < changed; j++) {
        const so = oa[j];
        const sc = ca[j];
        if (so && sc && norm(so.text) === norm(sc.text)) continue;
        push({
          original: so?.text ?? "",
          candidate: sc?.text ?? "",
          origStart: so?.start ?? op.end,
          origEnd: so?.end ?? op.end,
          candStart: sc?.start ?? cp.end,
          candEnd: sc?.end ?? cp.end,
        });
      }
    };

    for (const [mi, mj] of matches) {
      pushChanged(mi, mj);
      oi = mi + 1;
      ci = mj + 1;
    }
    pushChanged(os.length, cs.length);
  }

  return blocks;
}

/** 按逐句选择回填：未替换的句子保留原文，替换的句子取候选。 */
export function applyTextDiffBlocks(
  original: string,
  candidate: string,
  blocks: TextDiffBlock[],
  selected: boolean[],
): string {
  let out = "";
  let cursor = 0;
  blocks.forEach((block, index) => {
    if (block.origStart < cursor) return;
    out += original.slice(cursor, block.origStart);
    out += selected[index]
      ? candidate.slice(block.candStart, block.candEnd)
      : original.slice(block.origStart, block.origEnd);
    cursor = block.origEnd;
  });
  out += original.slice(cursor);
  return out;
}
