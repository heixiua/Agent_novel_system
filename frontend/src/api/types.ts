/** 与 backend FastAPI 对齐的类型定义 */

export type User = {
  id: string;
  username: string;
  display_name: string;
  is_admin: boolean;
};

export type Book = {
  id: string;
  slug: string;
  name: string;
  genre: string;
  /** 作品风格标签（可选，空串=未设） */
  style: string;
  /** 目标总字数（0=未设） */
  target_words: number;
  phase: string;
  flow: string;
  content_root: string;
  created_at: string | null;
  updated_at: string | null;
};

export type Chapter = {
  id: string;
  number: number;
  title: string;
  rel_path: string;
  md5: string;
  word_count: number;
  status: string;
  updated_at: string | null;
};

export type Asset = {
  id: string;
  kind: string;
  name: string;
  rel_path: string;
  summary: string;
  hidden_from_ai: boolean;
  reveal_volume: number;
  /** 设定卡结构化字段（旧稿 +别名 / +标签 / 核心属性） */
  aliases?: string[];
  tags?: string[];
  attributes?: { k: string; v: string }[];
  updated_at: string | null;
};

export type Task = {
  id: string;
  kind: string;
  book_id: string;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  step: string;
  progress: number;
  payload: Record<string, unknown>;
  result: string;
  error: string;
  checkpoint: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
};

export type LoginResult = {
  ok: boolean;
  access_token: string;
  token_type: string;
  user: User;
};

/** 大纲条目 */
export type OutlineItem = {
  rel_path: string;
  name: string;
  kind: "master" | "volume" | "arc" | "detail" | "card" | "worldview" | "task" | "other";
  bytes: number;
  modified: string;
};

export type OutlineCounts = Record<string, number>;

/** 章纲卡解析结果（后端 parse_card 产出） */
export type CardSection = {
  title: string;
  body: string;
  is_beats: boolean;
};

export type CardBeat = {
  title: string;
  budget: number | null;
  body: string;
};

export type CardParsed = {
  big_title: string;
  sections: CardSection[];
  beats: CardBeat[];
};

export type OutlineRead = {
  ok: boolean;
  rel_path: string;
  kind: OutlineItem["kind"];
  text: string;
  md5: string;
  card?: CardParsed;
};

/** 章纲卡结构化视图（字段级编辑用） */
export type CardSectionView = {
  key: string;
  title: string;
  body: string;
  subsections: string[];
  chars: number;
};

export type CardStructured = {
  ok: boolean;
  rel_path: string;
  big_title: string;
  intro: string;
  sections: CardSectionView[];
  md5: string;
  chars: number;
};

/** 上下文装配件 */
export type ContextPart = {
  label: string;
  source: string;
  bytes: number;
  missing: boolean;
  preview: string;
  text: string;
};

export type ContextAssembly = {
  ok: boolean;
  chapter: number;
  parts: ContextPart[];
  total_bytes: number;
  budget: number;
  within_budget: boolean;
  missing: string[];
  over_budget_parts: string[];
};

export type DraftItem = {
  rel_path: string;
  name: string;
  bytes: number;
  created: string;
};

/** 章纲卡片板（权威规格第六节） */
export type OutlineBoardCard = {
  no: number;
  title: string;
  summary: string;
  tags: { label: string; value: string }[];
  foreshadow_count: number;
  /** 相对书根的章纲卡真路径，例如 outlines/02_章纲卡/第01章.md */
  rel_path?: string;
};

export type OutlineBoardVolume = {
  volume_no: number;
  name: string;
  summary: string;
  meta: {
    chapters: number;
    body_chapters?: number;
    target_words: number | null;
    target_chapters: number | null;
    cards: number;
  };
  expand_content: string;
  /** 相对 outlines/ 的卷纲真路径，例如 01_大纲与规划/卷纲_第1卷.md */
  rel_path?: string;
  cards: OutlineBoardCard[];
};

export type OutlineBoard = {
  ok: boolean;
  global_card: { title: string; summary: string; empty: boolean };
  volumes: OutlineBoardVolume[];
  loaded_count: number;
  total: string;
};

/** 章节 AI 检测完成度 */
export type ChapterGateStatus = {
  ok: boolean;
  chapter: number;
  p0: number;
  p1: number;
  p2: number;
  verdict: string;
  checked_at: string | null;
  percent: number;
  duration_ms?: number | null;
  chars?: number | null;
  low_confidence?: boolean;
};

/** 体检结果（真跑机检 + 落 evidence） */
export type GateRunResult = {
  ok: boolean;
  available?: boolean;
  reason?: string;
  source?: "file" | "editor";
  verdict?: string;
  p0?: number;
  p1?: number;
  p2?: number;
  checked_at?: string;
  percent?: number;
  duration_ms?: number | null;
  chars?: number | null;
  low_confidence?: boolean;
  min_chars?: number;
  issues?: { level: string; kind: string; detail: string; hint?: string; from?: string }[];
  problems?: string[];
  unavailable?: { style: boolean; word_range: boolean; task_card: boolean };
  style_baseline?: string;
  task_card?: string;
  evidence?: string;
  note?: string;
};

/** 文风检查结果（本章 vs 文风基准样本） */
export type StyleCheckFingerprint = {
  sent_mean?: number;
  short_ratio?: number;
  wenbai?: number;
  dialogue_ratio?: number;
  first_person?: number;
  ai_words?: number;
  cjk?: number;
  lines?: number;
};

export type StyleCheckResult = {
  ok: boolean;
  available: boolean;
  /** 不可用时的原因（无基准 / 闸门挂了 / 正文为空），绝不当成通过 */
  reason?: string;
  source?: "file" | "editor";
  chars?: number;
  pass?: boolean;
  issues?: { kind: string; detail: string; hint?: string }[];
  before?: StyleCheckFingerprint;
  after?: StyleCheckFingerprint;
  thresholds?: { sent_mean: number; short_ratio: number; wenbai: number; dialogue_ratio: number };
  note?: string;
  /** 无基准时后端提示可以「用本章建基准」 */
  can_seed_from_chapter?: boolean;
  /** 实际用的基准文件（materials/正面样本.md 等） */
  baseline?: string;
};

/** AI 检测历史（evidence 记录全量） */
export type GateHistoryRecord = {
  file: string;
  mtime?: string;
  ts?: string | null;
  verdict?: string;
  p0?: number;
  p1?: number;
  p2?: number;
  chars?: number | null;
  duration_ms?: number | null;
  low_confidence?: boolean;
  checks?: Record<string, string>;
  model?: string;
  error?: string;
};

export type GateHistory = {
  ok: boolean;
  chapter: number;
  count: number;
  records: GateHistoryRecord[];
};

/** 统一 AI 会话（参考旧稿 session：多次 run + 撤销 + 材料挂载） */
export type ChatSession = {
  id: string;
  title: string;
  model: string;
  persona: string;
  materials: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
};

export type ChatProposalGuard = {
  ok: boolean;
  reason: string;
  renames: { old: string; new: string }[];
  f_changed: { f: string; old: string; new: string }[];
  preview_sha256: string;
};

export type ChatProposal = {
  op: string;
  target: string;
  content: string;
  reason: string;
  /** 写章纲卡时被规范化前的原路径 */
  normalized_from?: string;
  note?: string;
  /** 内容守卫（P2-04）：改名阻断提示 / 伏笔条目 diff / 写前哈希 */
  guard?: ChatProposalGuard;
};

export type ChatMaterial = {
  key: string;
  label: string;
  path: string;
  bytes: number;
  chars: number;
  included_chars: number;
  selected: boolean;
  missing: boolean;
  truncated: boolean;
  preview: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  run_id: string;
  proposed: ChatProposal[];
  created_at: string | null;
};

export type ChatRevert = {
  id: string;
  message_id: string;
  target_path: string;
  backup_path: string;
  created_at: string | null;
};

/** 定向续写意图（借鉴 AI-Novel 6 种 + 旧稿创作交接语义） */
export type ContinueIntent =
  | "continue"
  | "transition"
  | "dialogue"
  | "description"
  | "inner_thought"
  | "conflict";

/** 续写候选（人确认才插入） */
export type ContinueCandidate = {
  id: string;
  label: string;
  content: string;
  rationale: string;
  risk: string;
};

export type ContinueResult = {
  ok: boolean;
  intent: string;
  candidates: ContinueCandidate[];
  model?: string;
  degraded?: boolean;
  note?: string;
  chapter?: number;
  cursor?: number;
  error?: string;
  raw?: string;
};

/** 选中段局部改写（复用 ai/text-task kind=rewrite_selection，不写文件） */
export type RewriteSelectionResult = {
  ok: boolean;
  kind: string;
  text: string;
  model?: string;
  tier?: string;
  latency?: number;
  prompt?: { id: string; version: string; fingerprint: string };
  note?: string;
};

/** AI 审稿条目：三类问题，只读，不改正文 */
export type ReviewItem = {
  idx: number;
  /** 0=明确冲突 1=需作者确认 2=表达建议 */
  cat_i: 0 | 1 | 2;
  cat: string;
  quote: string;
  /** quote 前 20 字，整句找不到时用于定位 */
  anchor?: string;
  basis: string;
  suggest: string;
  related: string[];
  /** false=原句不在正文，只列条目，不硬高亮 */
  in_text: boolean;
};

export type ReviewResult = {
  ok: boolean;
  items: ReviewItem[];
  latency?: number;
  model?: string;
  prompt?: { id: string; version: string; fingerprint: string };
  /** 模型乱格式时给普通提示，不当失败弹窗 */
  warning?: string;
};

/** 资产关系边（旧稿设定卡的「关系」tab） */
export type AssetRelation = {
  id: string;
  direction: "in" | "out";
  label: string;
  note: string;
  symmetric: boolean;
  other_id: string;
  other_name: string;
};
