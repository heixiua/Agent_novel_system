import { useEffect, useMemo, useRef, useState, type ReactElement } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { appConfirm, appPrompt } from "@/features/ui/appDialogs";
import type {
  Asset,
  Book,
  Chapter,
  ChapterGateStatus,
  FinalReviewChecks,
  ConfirmedFact,
  ManuscriptAnnotation,
  OutlineItem,
  ReviewItem,
  User,
} from "@/api/types";
import {
  IconChart,
  IconCheck,
  IconChevronDown,
  IconClose,
  IconDoc,
  IconFullscreen,
  IconGear,
  IconGrid,
  IconInfo,
  IconList,
  IconMenu,
  IconMonitor,
  IconMore,
  IconPen,
  IconPlus,
  IconRefresh,
  IconSave,
  IconSearch,
  IconSort,
  IconSparkle,
  IconTrash,
} from "@/components/icons";
import { ContextMenu, type MenuItem } from "@/components/menu/ContextMenu";
import { GlassButton, MechNumber } from "@/components/Physical";
import { SearchEmpty } from "@/components/SearchEmpty";
import { SearchField } from "@/components/SearchField";
import { EscToClose } from "@/components/ui/EscToClose";
import { WholeArchivePanel } from "@/features/archive/WholeArchivePanel";
import { AssetCard } from "@/features/assets/AssetCard";
import { AssetEditor } from "@/features/assets/AssetEditor";
import { SuspenseEditor } from "@/features/assets/SuspenseEditor";
import { CharacterEditor } from "@/features/assets/CharacterEditor";
import { AssetsPanel } from "@/features/assets/AssetsPanel";
import { DocsPanel } from "@/features/docs/DocsPanel";
import { DocsWorkspace, type ArchiveTab } from "@/features/docs/DocsWorkspace";

import { ArcMapPanel } from "@/features/outlines/ArcMapPanel";
import { OutlineBoard } from "@/features/outlines/OutlineBoard";
import { OutlineCard } from "@/features/outlines/OutlineCard";
import { ContextPanel } from "@/features/production/ContextPanel";
import { ContinuePanel } from "@/features/production/ContinuePanel";
import { ChatPanel } from "@/features/workspace/ChatPanel";
import { SettingsPanel } from "@/features/workspace/SettingsPanel";
import { StylePanel } from "@/features/workspace/StylePanel";
import { BackupPanel } from "@/features/workspace/BackupPanel";
import { UsagePanel } from "@/features/workspace/UsagePanel";
import { StructureView } from "@/features/workspace/StructureView";
import { TaskListView } from "@/features/workspace/TaskListView";
import { TypographyPanel } from "@/features/workspace/TypographyPanel";
import { StyleCheckPanel, type StylePanelTab } from "@/features/workspace/StyleCheckPanel";
import { GateHistoryPanel } from "@/features/workspace/GateHistoryPanel";
import { ChapterTrashDialog } from "@/features/workspace/ChapterTrashDialog";
import { PolishPanel } from "@/features/workspace/PolishPanel";
import {
  SelectionRewritePanel,
  type SelectionRewriteMode,
} from "@/features/workspace/SelectionRewritePanel";
import { AiTextReviewDialog } from "@/features/workspace/AiTextReviewDialog";
import { ReviewPanel, reviewItemHits } from "@/features/workspace/ReviewPanel";
import { ReviewHighlightLayer } from "@/features/workspace/ReviewHighlightLayer";
import { AnnotationHighlightLayer } from "@/features/workspace/AnnotationHighlightLayer";
import { AdoptReviewDialog } from "@/features/workspace/AdoptReviewDialog";
import { applySavedPrefs, onPrefsChange, readPrefs, type Prefs } from "@/features/workspace/editorPrefs";

/** 顶栏模式条的语义：纯图标，激活态用主色底 */
type Mode = "write" | "structure" | "tasks" | "tools" | "catalog" | "outline" | "assets" | "search" | "focus";

/** 顶栏模式条（规格源：旧稿目录侧栏规格 —— 带文字按钮，不是纯图标） */
const MODES: { key: Mode; label: string; icon: (p: { size?: number }) => ReactElement; w: number }[] = [
  { key: "write", label: "写作", icon: IconPen, w: 82 },
  { key: "structure", label: "小说架构", icon: IconGrid, w: 110 },
  { key: "tasks", label: "任务", icon: IconList, w: 82 },
  { key: "tools", label: "工具", icon: IconGear, w: 112 },
  { key: "search", label: "搜索", icon: IconSearch, w: 82 },
  { key: "focus", label: "模式", icon: IconMonitor, w: 82 },
];

/**
 * 章名去掉与外部序号重复的章号前缀。
 * 章头左边已经有大号 "01"，标题再写 "第1章" 就是同一件事说两遍。
 * "第一章 雨夜" → "雨夜"；"雨夜" → "雨夜"；只剩章号 → 保留原样。
 */
function stripChapterNo(title?: string | null): string {
  const t = (title ?? "").trim();
  if (!t) return "";
  const stripped = t
    .replace(/^第\s*[0-9一二三四五六七八九十百零〇两]+\s*[章回节幕卷篇][\s:：·、.．—-]*/, "")
    .trim();
  return stripped || t;
}

/** 从草稿文件名 ch01_20261203_120000.json 取章号；取不到返回 null */
function draftChapterOf(name: string): number | null {
  const m = /^ch(\d+)/i.exec(name.replace(/^.*[\\/]/, ""));
  if (!m) return null;
  const n = parseInt(m[1], 10);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** 章节行检测完成度徽标：⟳{percent}% / 未检测；通过且 100% 用 accent */
function GateBadge({ gate }: { gate: ChapterGateStatus | null }) {
  if (!gate || typeof gate.percent !== "number") {
    return (
      <span className="flex shrink-0 items-center gap-0.5 text-2xs text-ink-3">
        <IconRefresh size={10} />
        未检测
      </span>
    );
  }
  const passed = gate.percent === 100 && gate.verdict === "pass";
  return (
    <span
      className={"flex shrink-0 items-center gap-0.5 text-2xs " + (passed ? "text-accent" : "text-ink-3")}
      title={gate.verdict || "检测状态"}
    >
      <IconRefresh size={10} />
      {gate.percent}%
    </span>
  );
}

export function WorkspacePage({ user }: { user: User }) {
  const { bookId = "" } = useParams();
  const [book, setBook] = useState<Book | null>(null);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  // O4：首进书时 chapters 初始为 []，直接渲染会闪「0 章」；必须区分
  // 「载入中 / 已成功（可能真是 0 章）/ 失败」，失败不能伪装成 0 章。
  const [chaptersLoaded, setChaptersLoaded] = useState(false);
  const [chapterLoadError, setChapterLoadError] = useState("");
  const [bookReloadKey, setBookReloadKey] = useState(0);
  const [baselineBusy, setBaselineBusy] = useState(false);
  /** 章节检测完成度：章号 → gate 状态（异步批量取，不阻塞首屏） */
  const [gateStatus, setGateStatus] = useState<Map<number, ChapterGateStatus>>(new Map());
  const [assets, setAssets] = useState<Asset[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});

  const [mode, setMode] = useState<Mode>("write");
  const [activeCh, setActiveCh] = useState<number | null>(null);
  const [text, setText] = useState("");
  /**
   * 编辑区里这段 text **属于哪一章**（P2-10）。
   *
   * 原来只认 activeCh：点第 2 章时先 setActiveCh(2)，正文还没读回来，
   * 侧栏就按「当前章」用 ch1 的实时字数显示，出现「第 2 章 +69 字但文件没变」。
   * 更糟的是这段窗口里打字/自动保存会串到另一章。现在一切以 textChapter 为准：
   * textChapter !== activeCh 时，编辑区只读、不计数、不暂存、不保存。
   */
  const [textChapter, setTextChapter] = useState<number | null>(null);
  /** 本次生成绑定在发起章（P2-10：切章不改归属，采纳只回这一章） */
  const [genChapter, setGenChapter] = useState<number | null>(null);
  /** 已请求取消（用于把「任务已取消」变成人话 toast，P3-07） */
  const [cancelRequested, setCancelRequested] = useState(false);
  // 章节回收站（P2-13）
  const [trashOpen, setTrashOpen] = useState(false);
  /** 超 3000 字提示条：用户点「不再提醒」后写 localStorage 永久关闭 */
  const [wordTipClosed, setWordTipClosed] = useState(
    () => typeof localStorage !== "undefined" && localStorage.getItem("novel.wordtip.closed") === "1",
  );
  const [dirty, setDirty] = useState(false);
  const [savePhase, setSavePhase] = useState<"idle" | "saving" | "saved">("idle");
  const saving = savePhase === "saving";
  const saveTimer = useRef<number | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  /** 最近一次导出的绝对路径（界面给「打开所在文件夹」，P1-01） */
  const [lastExport, setLastExport] = useState("");
  /** 本地还有几章未保存草稿（强杀/崩溃后提示，P2-02） */
  const [draftNotice, setDraftNotice] = useState(0);
  const [q, setQ] = useState("");
  /** 左栏搜索按当前视图分开：章节搜索不污染设定搜索 */
  const [assetQ, setAssetQ] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  const [outline, setOutline] = useState<OutlineItem | null>(null);
  const [asset, setAsset] = useState<Asset | null>(null);
  const [volOpen, setVolOpen] = useState(true);
  const [outlineView, setOutlineView] = useState<"files" | "arcmap">("files");
  // 操作菜单（卷 / 章）—— 规格：旧稿目录侧栏规格
  const [menu, setMenu] = useState<{ kind: "vol" | "ch" | "newasset"; x: number; y: number; ch?: number } | null>(null);
  // 设定悬浮编辑卡（null=关闭；{asset:null,kind}=新建）
  const [editorTarget, setEditorTarget] = useState<
    { asset: Asset | null; kind?: string } | null
  >(null);
  // 悬念专用悬浮卡（照旧稿新建悬念弹窗：阶段/强度/章节选择器）
  const [suspenseTarget, setSuspenseTarget] = useState<
    { asset: Asset | null } | null
  >(null);
  // 角色专用悬浮卡（照旧稿新建角色弹窗：定位/外貌/身世/多值字段）
  const [characterTarget, setCharacterTarget] = useState<
    { asset: Asset | null } | null
  >(null);
  // 全书档案弹窗（目录工具行：现状/随章变化/数值 3 tab）
  const [wholeArchiveOpen, setWholeArchiveOpen] = useState(false);
  // 设置面板（不同 agent 用不同模型）
  const [settingsOpen, setSettingsOpen] = useState(false);
  // P1-04：模型是否可用（null=还没查完，不拦）
  const [modelReady, setModelReady] = useState<boolean | null>(null);
  // 备份/恢复弹窗（审查 P2 #11：替代 window.prompt）
  const [backupOpen, setBackupOpen] = useState(false);
  // 用量统计（服务端账本；管理员可在此改额度）
  const [usageOpen, setUsageOpen] = useState(false);
  // 顶栏「工具」下拉
  const [toolsOpen, setToolsOpen] = useState(false);
  // 顶栏「模式」下拉（旧稿实测是 8 项菜单，不是一个视图切换）
  const [modeMenu, setModeMenu] = useState<{ x: number; y: number } | null>(null);
  // 侧栏「存储说明」浮层：顶栏 msg 只有 24ch，说明会被截成半句，单独给可读浮层
  const [storageTip, setStorageTip] = useState<{ x: number; y: number } | null>(null);
  const [bottomHidden, setBottomHidden] = useState(false);
  // 章头 Aa 排版面板 / 文风检查面板（P0-4）/ AI 检测（阶段B：同一浮窗两个页签）
  const [typoOpen, setTypoOpen] = useState(false);
  const [styleOpen, setStyleOpen] = useState<StylePanelTab | false>(false);
  // 阶段AU · P2 旁注（默认开；只在编辑态显示，不进正文/导出）与点侧标定位的 issue
  const [annotationsOn, setAnnotationsOn] = useState(true);
  const [annotations, setAnnotations] = useState<ManuscriptAnnotation[]>([]);
  const [debugFocus, setDebugFocus] = useState<number | null>(null);
  // 阶段AU · 责编终审对话框：采纳草稿前先过 4 条人眼勾选（不阻断，留痕）
  const [adoptTarget, setAdoptTarget] = useState<{ name: string; chapter: number | null } | null>(null);
  // 写作治理面板（P2：一键网文排版 / 节奏分析 / 投稿合规）
  const [polishTab, setPolishTab] = useState<null | "format" | "rhythm" | "compliance">(null);
  // 编辑提醒条（P2 标注层的落地版：不上标注层，改在正文上方挂可关闭提醒条）
  const [notesOpen, setNotesOpen] = useState(false);
  // AI 检测历史（P1-B：章节菜单 → evidence 全量记录）
  const [gateHistoryOpen, setGateHistoryOpen] = useState(false);
  // 历史草稿（审查 P2 #12：刷新后草稿面板消失，磁盘上的草稿再也拿不回来）
  const [draftsOpen, setDraftsOpen] = useState(false);
  const [draftList, setDraftList] = useState<{ name: string; bytes: number; created: string }[]>([]);
  // 目录多章编辑（P2）：多选模式 + 选中集合（章号）
  const [multiMode, setMultiMode] = useState(false);
  const [multiSel, setMultiSel] = useState<Set<number>>(new Set());

  // 文档/档案多开 tab（旧稿：顶部可切换+×关闭）
  const [archiveTabs, setArchiveTabs] = useState<ArchiveTab[]>([]);
  const [activeArchive, setActiveArchive] = useState(0);

  function openArchiveTab(tab: ArchiveTab) {
    setArchiveTabs((prev) => {
      // 同 kind+label 已开则切到它，不重复
      const idx = prev.findIndex((t) => t.kind === tab.kind && t.label === tab.label);
      if (idx >= 0) { setActiveArchive(idx); return prev; }
      setActiveArchive(prev.length);
      return [...prev, tab];
    });
  }
  const [inspectorOpen, setInspectorOpen] = useState(false); // 装配快照默认收起（旧稿正文区无右栏）
  const [styleTplOpen, setStyleTplOpen] = useState(false);
  // 统一 AI 会话右侧面板（照旧稿：顶栏 AI 按钮开关，默认收起）
  const [chatOpen, setChatOpen] = useState(false);
  // 「交给助手」预填（只填不发，人检查后再发）
  const [chatSeed, setChatSeed] = useState<{ text: string; at: number } | null>(null);
  // 左栏宽度可调（拖分隔条，localStorage 记忆）；窄屏自动收窄，保中间正文区
  // 自适应：默认宽度按视口比例算，13" 的 1366 和 27" 的 2560 不会同一把尺子
  const [vw, setVw] = useState(() => (typeof window === "undefined" ? 1440 : window.innerWidth));
  useEffect(() => {
    const onResize = () => setVw(window.innerWidth);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // 上次在设置面板调的排版/显示/保存：进页面就复原（localStorage 里存着）
  const [prefs, setPrefs] = useState<Prefs>(() => readPrefs());
  useEffect(() => {
    applySavedPrefs();
    // 设置面板改完会派发 moan:prefs，这里跟着重读（单一真源在 localStorage）
    return onPrefsChange(() => setPrefs(readPrefs()));
  }, []);

  // Ctrl/⌘ + K：把焦点送回左栏搜索；文档/章纲这些没有搜索条的视图不抢键
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "k") return;
      if (mode === "outline" || mode === "search") return;
      // 弹窗/遮罩在前时，不把焦点抢到背后的侧栏
      if (document.querySelector(".dlg, .veil")) return;
      e.preventDefault();
      searchRef.current?.focus();
      searchRef.current?.select();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode]);
  function clearSaveTimer() {
    if (saveTimer.current != null) {
      window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    }
  }

  // 已保存只做 1.4s 到达反馈；再次输入/切章立即回 idle
  useEffect(() => {
    if (savePhase === "saved" && dirty) {
      clearSaveTimer();
      setSavePhase("idle");
    }
  }, [dirty, savePhase]);
  useEffect(() => {
    clearSaveTimer();
    setSavePhase("idle");
  }, [activeCh]);
  useEffect(() => () => clearSaveTimer(), []);

  // P1-04：进书/关设置后查一次模型可用性；设置里配好模型，关掉就能直接生成。
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await api.getModelReadiness();
        if (alive) setModelReady(!!r.ready);
      } catch {
        if (alive) setModelReady(null);
      }
    })();
    return () => { alive = false; };
  }, [bookId, settingsOpen]);

  const leftMin = vw < 1100 ? 180 : 196;  // 左栏随屏长：1440 → 320（旧稿真值），1920 → 340，2560 → 380。
  // 上限放开到 400，否则 27" 上拖不动（原来 min(360,...) 把上限焊死）。
  const leftMax = Math.round(Math.min(400, Math.max(240, vw * 0.32)));
  const [leftWidth, setLeftWidth] = useState(() => {
    const saved = (() => {
      try { return Number(localStorage.getItem("moan:leftWidth")) || 0; } catch { return 0; }
    })();
    if (saved > 0) return Math.max(168, Math.min(400, saved));
    // 旧稿左栏固定 320；窄屏按比例收；大屏自然长到 340/380。
    if (window.innerWidth >= 2400) return 380;
    if (window.innerWidth >= 1700) return 340;
    return window.innerWidth >= 1360 ? 320 : Math.round(Math.max(196, window.innerWidth * 0.19));
  });
  const leftDrag = useRef(false);
  // 拖拽监听只挂一次：effect 若依赖 [leftWidth,leftMin,leftMax]，每拉一格都会卸载重挂，
  // 快速拖动时 mousemove 会落在重挂空档里丢掉。边界与当前宽度走 ref，监听保持稳定。
  const leftRange = useRef({ min: 196, max: 400 });
  leftRange.current = { min: leftMin, max: leftMax };
  const leftWidthRef = useRef(leftWidth);
  leftWidthRef.current = leftWidth;
  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!leftDrag.current) return;
      const { min, max } = leftRange.current;
      setLeftWidth(Math.max(min, Math.min(max, e.clientX)));
    };
    const up = () => {
      if (!leftDrag.current) return;
      leftDrag.current = false;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      try { localStorage.setItem("moan:leftWidth", String(leftWidthRef.current)); } catch { /* ignore */ }
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      document.body.style.userSelect = "";
    };
  }, []);
  // 右栏（AI 会话 / 装配快照）：宽屏占位，窄屏改浮层，不挤正文
  const rightWidth = Math.round(Math.max(260, Math.min(360, vw * 0.21)));
  const rightAsOverlay = vw < 1180;

  // 全景沉浸（旧稿「模式 → 全景沉浸」）：只留正文，Esc 退出
  const [immersive, setImmersive] = useState(false);
  useEffect(() => {
    if (!immersive) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setImmersive(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [immersive]);

  // 真实生成状态
  const [genRunning, setGenRunning] = useState(false);
  // 异步生成：当前任务的进度与 id（可取消）
  const [genProgress, setGenProgress] = useState<{ step: string; pct: number } | null>(null);
  const [genTaskId, setGenTaskId] = useState("");
  // 章节列表排序方向（章号正序/倒序）
  const [chapterSortDesc, setChapterSortDesc] = useState(false);
  const [genResult, setGenResult] = useState<{
    draft?: string;
    words?: number;
    model?: string;
    pass?: boolean;
    p1?: number;
    p2?: number;
    summary?: string;
    preview?: string;
    issues?: { level: string; type?: string; quote?: string; why: string; fix?: string }[];
    gates?: {
      ok?: boolean;
      all_available?: boolean;
      problems?: string[];
      verdict?: string;
      verdict_cn?: string;
      effective_p1?: number;
      p2_gate?: number;
      results?: Record<string, unknown>;
    } | null;
    autoAdopted?: boolean;
    adoptedTo?: string;
    repairRounds?: number;
    repairHistory?: { round: number; ok: boolean; before_words?: number; after_words?: number; p1?: number; pass?: boolean; error?: string }[];
    needsAttention?: boolean;
    autoApplyNote?: string;
    machineP1?: number;
    machineP2?: number;
  } | null>(null);
  const [genPanelOpen, setGenPanelOpen] = useState(false);
  // 整章生成的指令（留空则按章纲卡写）
  const [genInstruction, setGenInstruction] = useState("");
  // 多角色场景模拟：角色 agent 出回合，叙述者写非对白；慢，默认关
  const [sceneSim, setSceneSim] = useState(true);
  // AI 文本处理（去AI味/标题）：先出逐句对照，人确认后再改正文/标题
  const [aiTextReview, setAiTextReview] = useState<null | {
    kind: "deai" | "title";
    chapter: number;
    original: string;
    candidate: string;
  }>(null);
  // 预览：先给结果里的前 800 字，点「查看全文」再取草稿全文
  const [genFullText, setGenFullText] = useState<string | null>(null);
  const [genLoadingFull, setGenLoadingFull] = useState(false);

  // 定向续写悬浮面板（打开时记录光标位置；不自动改正文，人挑候选插入）
  const [continueOpen, setContinueOpen] = useState(false);
  const [continueCursor, setContinueCursor] = useState(0);
  const editorRef = useRef<HTMLTextAreaElement>(null);

  // 选中段改写：浮动条 → 对照面板 → 人点采用才替换选区
  const [selMenu, setSelMenu] = useState<{ start: number; end: number; text: string; x: number; y: number } | null>(null);
  const [rwOpen, setRwOpen] = useState(false);
  const [rwMode, setRwMode] = useState<SelectionRewriteMode>("polish");
  const [rwSelected, setRwSelected] = useState("");
  const [rwStart, setRwStart] = useState(0);
  const [rwEnd, setRwEnd] = useState(0);
  const [rwInstruction, setRwInstruction] = useState("");
  const [rwCandidate, setRwCandidate] = useState("");
  const [rwRunning, setRwRunning] = useState(false);
  const [rwError, setRwError] = useState("");
  const [rewriteUndo, setRewriteUndo] = useState<{ start: number; end: number; before: string } | null>(null);
  const [aiTextUndo, setAiTextUndo] = useState<string | null>(null);

  // AI 审稿：只读，三类高亮；点条目定位正文
  const [aiReviewOpen, setAiReviewOpen] = useState(false);
  const [aiReviewItems, setAiReviewItems] = useState<ReviewItem[]>([]);
  const [aiReviewActive, setAiReviewActive] = useState<number | null>(null);
  const [aiReviewCats, setAiReviewCats] = useState<Set<number>>(new Set());
  const [aiReviewRunning, setAiReviewRunning] = useState(false);
  const [aiReviewError, setAiReviewError] = useState("");
  const [aiReviewWarning, setAiReviewWarning] = useState("");
  const [aiReviewLatency, setAiReviewLatency] = useState<number | undefined>(undefined);
  const [aiReviewModel, setAiReviewModel] = useState<string | undefined>(undefined);
  const rwSeq = useRef(0);
  const aiReviewSeq = useRef(0);
  /** 章正文加载序号：连点章节时只认最后一次（P2-10） */
  const hydrateSeq = useRef(0);
  /** 异步回调里读"用户现在停在哪一章"（闭包里的 activeCh 是旧的） */
  const activeChRef = useRef<number | null>(null);
  activeChRef.current = activeCh;

  // 切章/换书：选区浮条、改写预览、审稿结果都只属于原章，必须清掉，不能把上一章的高亮盖到新章
  useEffect(() => {
    setSelMenu(null);
    setRwOpen(false);
    setRwCandidate("");
    setRwError("");
    setRewriteUndo(null);
    setAiTextUndo(null);
    setAiTextReview(null);
    setAiReviewOpen(false);
    setAiReviewItems([]);
    setAiReviewActive(null);
    setAiReviewCats(new Set());
    setAiReviewError("");
    setAiReviewWarning("");
    setAiReviewLatency(undefined);
    setAiReviewModel(undefined);
  }, [activeCh, bookId]);

  function openContinue() {
    if (activeCh == null) return;
    const ta = editorRef.current;
    const c = ta ? ta.selectionStart : text.length;
    setContinueCursor(c);
    setContinueOpen(true);
  }

  function insertContinue(pos: number, content: string) {
    const next = text.slice(0, pos) + content + text.slice(pos);
    setText(next);
    setDirty(true);
    setMsg("");
    setContinueOpen(false);
    // 插入后把光标放到新内容末尾
    requestAnimationFrame(() => {
      const ta = editorRef.current;
      if (ta) {
        const end = pos + content.length;
        ta.focus();
        ta.setSelectionRange(end, end);
      }
    });
  }

  /** 选中段的默认指令：可被输入框里的自定义要求覆盖 */
  function defaultRewriteInstruction(mode: SelectionRewriteMode): string {
    if (mode === "rewrite") return "换一种更自然的说法，保留原意、人物口吻与事实。";
    if (mode === "compress") return "压缩冗余，保留关键信息与动作，不丢情节。";
    if (mode === "expand") return "补充细节、动作或心理，不新增情节，不改变事实。";
    return "只顺句子，改掉拗口和重复，不改变事实、口吻和情节。";
  }

  /** 鼠标/键盘选完一段后，在选区所在行附近给出浮动条 */
  /** 用镜像 div 测选区起点的屏幕坐标；textarea 没有 caret 坐标 API，按行号估算会在自动换行时飘走。 */
  function caretPoint(ta: HTMLTextAreaElement, value: string, pos: number) {
    const cs = getComputedStyle(ta);
    const rect = ta.getBoundingClientRect();
    const mirror = document.createElement("div");
    const copy = [
      "font-family", "font-size", "font-weight", "font-style", "line-height",
      "letter-spacing", "word-spacing", "text-indent", "text-align", "text-transform",
      "padding-top", "padding-right", "padding-bottom", "padding-left",
      "border-top-width", "border-right-width", "border-bottom-width", "border-left-width",
      "border-top-style", "border-right-style", "border-bottom-style", "border-left-style",
      "box-sizing", "white-space", "overflow-wrap", "word-break", "tab-size",
    ];
    for (const key of copy) mirror.style.setProperty(key, cs.getPropertyValue(key));
    mirror.style.position = "fixed";
    mirror.style.left = `${rect.left}px`;
    mirror.style.top = `${rect.top}px`;
    mirror.style.width = `${ta.offsetWidth}px`;
    mirror.style.height = "auto";
    mirror.style.visibility = "hidden";
    mirror.style.pointerEvents = "none";
    mirror.style.zIndex = "-1";
    mirror.style.overflow = "visible";
    mirror.textContent = value.slice(0, pos);
    const marker = document.createElement("span");
    marker.textContent = "\u200b";
    mirror.appendChild(marker);
    document.body.appendChild(mirror);
    const mr = marker.getBoundingClientRect();
    mirror.remove();
    return { x: mr.left, y: mr.top - ta.scrollTop };
  }

  function captureSelection() {
    const ta = editorRef.current;
    if (!ta || activeCh == null) return;
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    if (end - start < 2) {
      setSelMenu(null);
      return;
    }
    if (end - start > 2000) {
      setSelMenu(null);
      setMsg("选中段过长（上限 2000 字），请分段改写");
      return;
    }
    const point = caretPoint(ta, text, start);
    const y = Math.max(64, Math.min(window.innerHeight - 56, point.y - 46));
    // 横向固定在正文左缘：镜像 div 与 textarea 的长文换行会有 1–2 字漂移，横向跟 caret 会飘到行尾
    const x = Math.max(12, Math.min(window.innerWidth - 292, ta.getBoundingClientRect().left + 24));
    setSelMenu({ start, end, text: text.slice(start, end), x, y });
  }

  async function runSelectionRewrite(
    mode: SelectionRewriteMode,
    selected: string,
    start: number,
    end: number,
    instruction: string,
  ) {
    if (!selected.trim()) {
      setRwError("先选中要改写的一段");
      return;
    }
    if (selected.replace(/\s/g, "").length > 2000) {
      setRwError("选中段过长（上限 2000 字），请分段改写");
      return;
    }
    if (!bookId || activeCh == null) return;
    const seq = ++rwSeq.current;
    setRwMode(mode);
    setRwSelected(selected);
    setRwStart(start);
    setRwEnd(end);
    setRwRunning(true);
    setRwError("");
    setRwCandidate("");
    try {
      const r = await api.rewriteSelection(
        bookId,
        selected,
        instruction.trim() || defaultRewriteInstruction(mode),
        text.slice(Math.max(0, start - 500), start),
        text.slice(end, Math.min(text.length, end + 500)),
      );
      if (seq !== rwSeq.current) return;
      setRwCandidate((r.text || "").trim());
    } catch (e) {
      if (seq !== rwSeq.current) return;
      setRwError(e instanceof Error ? e.message : "改写失败");
    } finally {
      if (seq === rwSeq.current) setRwRunning(false);
    }
  }

  function openSelectionRewrite(mode: SelectionRewriteMode) {
    if (!selMenu) return;
    const sel = selMenu;
    const instruction = defaultRewriteInstruction(mode);
    setRwOpen(true);
    setRwInstruction(instruction);
    setRwCandidate("");
    setRwError("");
    setSelMenu(null);
    void runSelectionRewrite(mode, sel.text, sel.start, sel.end, instruction);
  }

  function changeRewriteMode(mode: SelectionRewriteMode) {
    setRwMode(mode);
    void runSelectionRewrite(mode, rwSelected, rwStart, rwEnd, rwInstruction);
  }

  function applySelectionRewrite() {
    if (!rwCandidate.trim()) return;
    const before = text.slice(rwStart, rwEnd);
    const next = text.slice(0, rwStart) + rwCandidate + text.slice(rwEnd);
    setText(next);
    setDirty(true);
    setMsg("已替换选区，改动未保存");
    setRwOpen(false);
    setRewriteUndo({ start: rwStart, end: rwStart + rwCandidate.length, before });
    const end = rwStart + rwCandidate.length;
    requestAnimationFrame(() => {
      const ta = editorRef.current;
      if (ta) {
        ta.focus();
        ta.setSelectionRange(end, end);
      }
    });
  }

  function undoSelectionRewrite() {
    if (!rewriteUndo) return;
    const { start, end, before } = rewriteUndo;
    setText(text.slice(0, start) + before + text.slice(end));
    setDirty(true);
    setMsg("已撤回上次选区改写（仍未保存）");
    setRewriteUndo(null);
    requestAnimationFrame(() => {
      const ta = editorRef.current;
      if (ta) {
        ta.focus();
        ta.setSelectionRange(start, start + before.length);
      }
    });
  }

  async function runReview() {
    if (activeCh == null) return;
    if (!text.trim()) {
      setAiReviewOpen(true);
      setAiReviewItems([]);
      setAiReviewError("当前章没有正文，先写一点再审稿。");
      return;
    }
    if (text.length > 60000) {
      setAiReviewOpen(true);
      setAiReviewItems([]);
      setAiReviewError(`章节正文过长（${text.length} 字，上限 60000 字），请分段审稿。`);
      return;
    }
    const ch = activeCh;
    const seq = ++aiReviewSeq.current;
    setAiReviewOpen(true);
    setAiReviewRunning(true);
    setAiReviewError("");
    setAiReviewWarning("");
    setAiReviewActive(null);
    try {
      const r = await api.reviewChapter(bookId, ch, text, 8);
      if (seq !== aiReviewSeq.current || activeChRef.current !== ch) return;
      setAiReviewItems(r.items || []);
      setAiReviewWarning(r.warning || "");
      setAiReviewLatency(r.latency);
      setAiReviewModel(r.model);
      setAiReviewCats(new Set());
    } catch (e) {
      if (seq !== aiReviewSeq.current || activeChRef.current !== ch) return;
      setAiReviewItems([]);
      setAiReviewError(e instanceof Error ? e.message : "审稿失败");
    } finally {
      if (seq === aiReviewSeq.current) setAiReviewRunning(false);
    }
  }

  function openAiReview() {
    // 已有一轮结果时先展开面板看结果，不重复烧 Token；要重跑用面板里的“重新审稿”
    if (aiReviewItems.length > 0) {
      setAiReviewOpen(true);
      return;
    }
    void runReview();
  }

  function selectReviewItem(idx: number) {
    setAiReviewActive(idx);
    const it = aiReviewItems.find((x) => x.idx === idx);
    if (!it) return;
    const hit = reviewItemHits(text, it);
    if (!hit) return;
    const ta = editorRef.current;
    if (!ta) return;
    ta.focus();
    // 不用原生选区：原生选区会把整段文字刷成灰块，和高亮框叠在一起，
    // 用户会看到“框没框住”的双层底色。这里只落光标，视觉完全交给高亮层。
    ta.setSelectionRange(hit.start, hit.start);
    // 用高亮层里同一条 mark 的实测位置滚动；没有 mark 时退回按换行数估算
    requestAnimationFrame(() => {
      const mark = document.querySelector<HTMLElement>(`mark[data-review-idx="${idx}"]`);
      if (mark) {
        const tr = ta.getBoundingClientRect();
        const mr = mark.getBoundingClientRect();
        ta.scrollTop = Math.max(0, ta.scrollTop + (mr.top - tr.top) - ta.clientHeight / 3);
        return;
      }
      const cs = getComputedStyle(ta);
      const lh = parseFloat(cs.lineHeight) || 24;
      const padTop = parseFloat(cs.paddingTop) || 0;
      const lineIndex = text.slice(0, hit.start).split("\n").length - 1;
      ta.scrollTop = Math.max(0, padTop + lineIndex * lh - ta.clientHeight / 3);
    });
  }

  function toggleReviewCat(i: 0 | 1 | 2) {
    setAiReviewCats((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
    setAiReviewActive(null);
  }

  /** 生成正文：走后台 worker（提交即返回，轮询进度，可取消）。 */
  async function runGenerate(instruction = "") {
    if (activeCh == null || genRunning) return;
    if (textChapter !== activeCh) {
      setErr("这一章正文还没加载完，先别生成（避免把别的章内容当上下文）");
      return;
    }
    // P1-04：没配模型就别把用户送进一个注定失败的 15 分钟任务
    if (modelReady === false) {
      setErr("还没有可用的模型通道，先去设置里配置模型");
      setSettingsOpen(true);
      return;
    }
    // P2-10：生成绑定在发起章。之后切章不改变归属，采纳也只回这一章。
    const chapter = activeCh;
    setGenChapter(chapter);
    setCancelRequested(false);
    setGenRunning(true);
    setGenResult(null);
    setGenFullText(null);
    setGenPanelOpen(true);
    setErr("");
    setGenProgress({ step: `第 ${chapter} 章 · 提交中`, pct: 0 });
    setGenTaskId("");
    try {
      const sub = await api.generateChapterAsync(bookId, chapter, instruction, true, true, sceneSim);
      if (!sub.ok || !sub.task_id) {
        setErr(sub.note || "提交失败");
        return;
      }
      setGenTaskId(sub.task_id);
      // 轮询（最多 15 分钟）
      const deadline = Date.now() + 15 * 60 * 1000;
      let final: { status: string; result: string; error: string } | null = null;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 1500));
        const t = await api.getTask(sub.task_id);
        if (!t.ok) continue;
        const task = t.task;
        setGenProgress({ step: `第 ${chapter} 章 · ${task.step || "…"}`, pct: task.progress });
        if (["succeeded", "failed", "cancelled"].includes(task.status)) {
          final = task;
          break;
        }
      }
      if (!final) {
        setErr("生成超时（15 分钟），任务仍在后台跑，可稍后查看任务列表");
        return;
      }
      if (final.status === "cancelled") {
        // P3-07：取消要有明确反馈，不是面板一关就没了
        setMsg(`已取消本次生成（第 ${chapter} 章没有改动）`);
        setGenPanelOpen(false);
        setGenResult(null);
        return;
      }
      if (final.status !== "succeeded") {
        setErr(final.error || `生成失败（任务状态 ${final.status}）`);
        return;
      }
      let res: Record<string, unknown> = {};
      try { res = JSON.parse(final.result || "{}"); } catch { res = {}; }
      setGenResult({
        draft: res.draft as string | undefined,
        words: res.words as number | undefined,
        model: res.model as string | undefined,
        pass: res.check_pass as boolean | undefined,
        p1: res.p1 as number | undefined,
        p2: res.p2 as number | undefined,
        summary: (res.summary as string | undefined) ?? "",
        preview: (res.preview as string | undefined) ?? "",
        issues: (res.issues as { level: string; why: string }[] | undefined) ?? [],
        gates: (res.gates as NonNullable<typeof genResult>["gates"]) ?? null,
      });
      // 用户已经切到别的章：明说结果属于哪一章，别让他以为当前章写好了
      if (activeChRef.current !== chapter) {
        setMsg(`第 ${chapter} 章生成完成（草稿未进正文）。切回第 ${chapter} 章再「采纳」。`);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "生成失败");
    } finally {
      setGenRunning(false);
      setGenProgress(null);
      setGenTaskId("");
    }
  }

  /** 一键下一章：生成 → 自动修 2 轮 → 质检/机检 → 后端自动写入；失败不覆盖。 */
  async function runGenerateNext(instruction = "") {
    if (genRunning) return;
    if (dirty) {
      setErr("当前章还有未保存修改。先保存，再生成下一章；否则下一章读不到你刚写的内容。");
      return;
    }
    if (modelReady === false) {
      setErr("还没有可用的模型通道，先去设置里配置模型");
      setSettingsOpen(true);
      return;
    }
    setGenChapter(null);
    setCancelRequested(false);
    setGenRunning(true);
    setGenResult(null);
    setGenFullText(null);
    setGenPanelOpen(true);
    setErr("");
    setMsg("");
    setGenProgress({ step: "定位下一章…", pct: 0 });
    setGenTaskId("");
    try {
      const sub = await api.generateNextChapterAsync(bookId, instruction, 2, true, sceneSim);
      if (!sub.ok || !sub.task_id) {
        setErr(sub.note || "提交失败");
        return;
      }
      const chapter = sub.chapter;
      setGenChapter(chapter);
      setGenTaskId(sub.task_id);
      const deadline = Date.now() + 20 * 60 * 1000;
      let final: { status: string; result: string; error: string } | null = null;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 1500));
        const t = await api.getTask(sub.task_id);
        if (!t.ok) continue;
        const task = t.task;
        setGenProgress({ step: `第 ${chapter} 章 · ${task.step || "…"}`, pct: task.progress });
        if (["succeeded", "failed", "cancelled"].includes(task.status)) {
          final = task;
          break;
        }
      }
      if (!final) {
        setErr("生成超时（20 分钟），任务仍在后台跑，可稍后在任务列表查看");
        return;
      }
      if (final.status === "cancelled") {
        setMsg(`已取消本次生成（第 ${chapter} 章没有改动）`);
        setGenPanelOpen(false);
        return;
      }
      if (final.status !== "succeeded") {
        setErr(final.error || `生成失败（任务状态 ${final.status}）`);
        return;
      }
      let res: Record<string, unknown> = {};
      try { res = JSON.parse(final.result || "{}"); } catch { res = {}; }
      setGenResult({
        draft: res.draft as string | undefined,
        words: res.words as number | undefined,
        model: res.model as string | undefined,
        pass: res.check_pass as boolean | undefined,
        p1: res.p1 as number | undefined,
        p2: res.p2 as number | undefined,
        summary: (res.summary as string | undefined) ?? "",
        preview: (res.preview as string | undefined) ?? "",
        issues: (res.issues as { level: string; why: string }[] | undefined) ?? [],
        gates: (res.gates as NonNullable<typeof genResult>["gates"]) ?? null,
        autoAdopted: res.auto_adopted as boolean | undefined,
        adoptedTo: res.adopted_to as string | undefined,
        repairRounds: res.repair_rounds as number | undefined,
        repairHistory: res.repair_history as NonNullable<typeof genResult>["repairHistory"],
        needsAttention: res.needs_attention as boolean | undefined,
        autoApplyNote: res.auto_apply_note as string | undefined,
        machineP1: res.machine_p1 as number | undefined,
        machineP2: res.machine_p2 as number | undefined,
      });
      const list = await api.listChapters(bookId);
      setChapters(list.chapters);
      const adopted = !!res.auto_adopted;
      if (adopted) {
        setActiveCh(chapter);
        setTextChapter(null);
        await hydrateChapter(chapter);
      }
      setMsg(
        adopted
          ? `第 ${chapter} 章已生成并自动写入${res.needs_attention ? "（仍有 P1，已标待处理，请复核）" : "，可直接接着改"}`
          : `第 ${chapter} 章生成完成，但未自动写入：${
              res.auto_apply_note ? String(res.auto_apply_note) : res.error ? String(res.error) : "见任务详情"
            }`,
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "生成下一章失败");
    } finally {
      setGenRunning(false);
      setGenProgress(null);
      setGenTaskId("");
    }
  }

  /** 取消正在跑的生成任务 */
  async function cancelGenerate() {
    if (!genTaskId) return;
    setCancelRequested(true);
    try {
      await api.cancelTask(genTaskId);
      setMsg("正在取消本次生成…");
    } catch (e) {
      setCancelRequested(false);
      setErr(e instanceof Error ? e.message : "取消失败");
    }
  }

  async function adoptDraft(
    name: string,
    opts?: {
      human_ok?: boolean;
      final_review?: FinalReviewChecks;
      confirmed_facts?: ConfirmedFact[];
    },
  ): Promise<boolean> {
    try {
      const r = await api.adoptDraft(bookId, name, opts);
      const target = r.chapter ?? genChapter ?? activeCh;
      if (target == null) {
        setErr("这份草稿没有章号信息，先「重建索引」再采纳");
        return false;
      }
      setMsg(
        `已采纳到第 ${target} 章（${r.word_count} 字${r.status === "review" ? " · 状态 review/未过审" : ""}）`,
      );
      // 只有正停在这一章时才刷新编辑区；人在别的章就别把正文换掉（P2-10）
      if (target === activeChRef.current) {
        const rc = await api.readChapter(bookId, target);
        setText(rc.text);
        setTextChapter(target);
        setDirty(false);
      }
      const ch = await api.listChapters(bookId);
      setChapters(ch.chapters);
      // P2-07：采纳后按后端 gate-status 刷新该章 percent 与字数，不本地猜 100%
      void refreshGateFor(target);
      setGenPanelOpen(false);
      setGenResult(null);
      return true;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "采纳失败");
      return false;
    }
  }

  /** 结果面板只带了前 800 字，点开再看草稿全文 */
  async function loadDraftFull() {
    if (!genResult?.draft || genLoadingFull) return;
    const name = genResult.draft.replace(/^drafts\//, "");
    setGenLoadingFull(true);
    try {
      const r = await api.readDraft(bookId, name);
      const t = r.draft?.text;
      setGenFullText(typeof t === "string" ? t : "");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取草稿失败");
    } finally {
      setGenLoadingFull(false);
    }
  }

  useEffect(() => {
    let alive = true;
    setChaptersLoaded(false);
    setChapterLoadError("");
    setChapters([]);
    (async () => {
      // 三个接口必须各自结算：设定接口挂了不能把章节列表一起带下水。
      // 用户实测过「0 章 · 0 字，但点新建说第1章已存在」——就是 all 里一个 500 拖垮了全部。
      const [bRes, chRes, asRes] = await Promise.allSettled([
        api.getBook(bookId),
        api.listChapters(bookId),
        api.listAssets(bookId),
      ]);
      if (!alive) return;
      if (bRes.status === "fulfilled") setBook(bRes.value.book);
      const chList = chRes.status === "fulfilled" ? chRes.value.chapters : [];
      if (chRes.status === "fulfilled") {
        setChapters(chList);
        setChapterLoadError("");
      } else {
        // 失败就保持「载入失败 + 重试」，绝不当成 0 章
        setChapterLoadError("章节列表载入失败");
      }
      setChaptersLoaded(true);
      if (asRes.status === "fulfilled") {
        setAssets(asRes.value.assets);
        setCounts(asRes.value.counts);
      }
      const failed: string[] = [];
      if (bRes.status === "rejected") failed.push("书籍信息");
      if (chRes.status === "rejected") failed.push("章节列表");
      if (asRes.status === "rejected") failed.push("设定");
      if (failed.length && chRes.status !== "rejected") {
        setErr(`部分数据没加载出来：${failed.join(" / ")}。其余功能可继续用，重启应用可重试。`);
      }
      if (chList.length) {
        const first = chList[0].number;
        setActiveCh(first);
        // 与手动点章节走同一条路，本地草稿才会被提示恢复（审查 P2）
        // 首次进书后端可能还没完全就绪：单次失败不能让界面永远停在
        // “载入章节中…”，这里退避重试 3 次，再失败才报可点重试的错误。
        let lastErr: unknown = null;
        for (let attempt = 0; attempt < 3; attempt++) {
          try {
            await hydrateChapter(first);
            lastErr = null;
            break;
          } catch (e) {
            lastErr = e;
            if (!alive) return;
            await new Promise((resolve) => window.setTimeout(resolve, 350 * (attempt + 1)));
          }
        }
        if (lastErr && alive) {
          setErr(lastErr instanceof Error ? lastErr.message : "首章正文载入失败");
        }
      }
      // 内测 P2-02：上次强杀/崩溃留下的未保存草稿，进书就先告诉用户有几章，
      // 不要等他点开那一章才弹 confirm（WebView 之前不持久，现在 private_mode=False 才留得住）
      try {
        const prefix = `moan:draft:${bookId}:`;
        let n = 0;
        for (let i = 0; i < localStorage.length; i++) {
          if ((localStorage.key(i) || "").startsWith(prefix)) n += 1;
        }
        if (alive) setDraftNotice(n);
      } catch {
        /* 隐私模式读不到就跳过 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [bookId, bookReloadKey]);

  // B-1：外部 API `POST /chapters`（Agent/脚本）建章后，左侧列表必须自己出现，
  // 不能等用户切书或手动刷新。轮询很轻（只读列表），窗口隐藏时停。
  useEffect(() => {
    let alive = true;
    async function syncList() {
      if (document.visibilityState === "hidden") return;
      try {
        const r = await api.listChapters(bookId);
        if (!alive) return;
        setChapters((prev) => (JSON.stringify(prev) === JSON.stringify(r.chapters) ? prev : r.chapters));
      } catch {
        /* 网络抖动不打扰写作，下一轮再试 */
      }
    }
    const timer = window.setInterval(() => void syncList(), 3000);
    const onVisible = () => {
      if (document.visibilityState === "visible") void syncList();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [bookId]);

  /** 章节检测完成度：异步批量取每章 gate 状态，拿到再更新，不阻塞首屏 */
  useEffect(() => {
    let alive = true;
    setGateStatus(new Map());
    const nums = chapters.map((c) => c.number);
    if (!nums.length) return () => { alive = false; };
    const gateApi = api as unknown as {
      getChapterGateStatus?: (bid: string, n: number) => Promise<ChapterGateStatus>;
    };
    if (!gateApi.getChapterGateStatus) return () => { alive = false; }; // API 未落地，保留「未检测」
    void (async () => {
      const results = await Promise.allSettled(
        nums.map((n) => gateApi.getChapterGateStatus!(bookId, n)),
      );
      if (!alive) return;
      const m = new Map<number, ChapterGateStatus>();
      results.forEach((r, i) => {
        if (r.status === "fulfilled" && r.value && r.value.ok !== false) {
          m.set(nums[i], r.value);
        }
      });
      setGateStatus(m);
    })();
    return () => {
      alive = false;
    };
  }, [bookId, chapters]);

  /**
   * 把某章正文读进编辑区，并处理"本地还有没保存的草稿"这件事。
   *
   * 审查 P2：首屏加载原来直接 readChapter + setText，绕过了这里的草稿比对，
   * 结果刷新后直接显示磁盘正文、草稿静默留在 localStorage 里，用户以为丢了。
   * 现在首次进入和手动点章节走同一条路。
   */
  async function hydrateChapter(n: number) {
    const seq = ++hydrateSeq.current;
    const r = await api.readChapter(bookId, n);
    // 连点章节时后到的旧响应不能覆盖新章（否则正文/字数又串）
    if (seq !== hydrateSeq.current) return;
    // 只在本地内容与磁盘不同时提示，不自动覆盖磁盘，避免把别人的修改顶掉。
    const local = readLocalDraft(n);
    if (local && local.t !== r.text) {
      const when = local.at ? new Date(local.at).toLocaleString() : "上次编辑";
      if (await appConfirm(`发现未保存的本地草稿（${when}），要恢复吗？\n选「丢弃草稿」则丢弃该草稿、使用磁盘内容。`, {
        title: "恢复本地草稿",
        confirmText: "恢复",
        cancelText: "丢弃草稿",
      })) {
        setText(local.t);
        setTextChapter(n);
        setDirty(true);
        return;
      }
      clearLocalDraft(n);
    }
    setText(r.text);
    setTextChapter(n);
    setDirty(false);
  }

  async function openChapter(n: number) {
    if (dirty && !(await appConfirm("当前章有未保存修改，确定切换？", {
      title: "切换章节",
      confirmText: "切换",
      cancelText: "留在本章",
    }))) return;
    setActiveCh(n);
    // 正文归属先清空：读回来之前不计数、不暂存、不可保存（P2-10）
    setTextChapter(null);
    setMsg("");
    setOutline(null);
    setAsset(null);
    setMode("write");
    try {
      await hydrateChapter(n);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取失败");
    }
  }

  async function save() {
    if (activeCh == null) return;
    // 正文还是上一章的（切换中）→ 绝不保存，否则会把 A 章正文写进 B 章（P2-10）
    if (textChapter !== activeCh) {
      setErr("正文还没加载完，先别保存（避免把上一章内容写进这一章）");
      return;
    }
    clearSaveTimer();
    setSavePhase("saving");
    setMsg("");
    try {
      // 乐观锁：带上加载时那一版的 md5，服务端发现已变会返回 409 而不是静默覆盖
      const base = chapters.find((c) => c.number === activeCh)?.md5;
      await api.updateChapter(bookId, activeCh, { text, base_md5: base || undefined });
      setMsg("已保存");
      setDirty(false);
      setAiTextUndo(null);
      clearLocalDraft(activeCh);
      const ch = await api.listChapters(bookId);
      setChapters(ch.chapters);
      // P2-07：保存成功后同样按后端 gate-status 刷新，无 evidence 仍保持 0%
      void refreshGateFor(activeCh);
      setSavePhase("saved");
      saveTimer.current = window.setTimeout(() => {
        setSavePhase("idle");
        saveTimer.current = null;
      }, 1400);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
      setSavePhase("idle");
    }
  }

  // ---------------- 本地暂存（审查 P2 #8：刷新丢未保存正文） ----------------
  function localDraftKey(n: number) {
    return `moan:draft:${bookId}:${n}`;
  }
  function stashLocalDraft(n: number, t: string) {
    try {
      if (t) localStorage.setItem(localDraftKey(n), JSON.stringify({ t, at: Date.now() }));
      else localStorage.removeItem(localDraftKey(n));
    } catch {
      /* 配额满/隐私模式：不影响主流程 */
    }
  }
  function readLocalDraft(n: number): { t: string; at: number } | null {
    try {
      const raw = localStorage.getItem(localDraftKey(n));
      if (!raw) return null;
      const v = JSON.parse(raw) as { t?: string; at?: number };
      return v && typeof v.t === "string" ? { t: v.t, at: v.at || 0 } : null;
    } catch {
      return null;
    }
  }
  function clearLocalDraft(n: number) {
    try {
      localStorage.removeItem(localDraftKey(n));
    } catch {
      /* ignore */
    }
  }

  // 不在关闭/刷新时弹浏览器原生确认：WebView 原生弹窗会露 127.0.0.1:端口。
  // 未保存正文已由输入时的 stashLocalDraft 落到 localStorage，下次打开走应用内「恢复本地草稿」。

  const reloadAssets = async () => {    try {
      const as = await api.listAssets(bookId);
      setAssets(as.assets);
      setCounts(as.counts);
    } catch {
      /* 忽略 */
    }
  };

  /** 章节操作（真接线，不是假提示） */
  const reloadChapters = async () => {
    const r = await api.listChapters(bookId);
    setChapters(r.chapters);
    return r.chapters;
  };

  /**
   * P2-07：按后端 GET /chapters/{n}/gate-status 的 percent 定向刷新该章检测徽标。
   * 不本地猜 100%；无 evidence 后端返回 0%，这里原样保留；接口失败也不改写既有状态。
   */
  async function refreshGateFor(n: number) {
    try {
      const gate = await api.getChapterGateStatus(bookId, n);
      if (gate && gate.ok !== false) {
        setGateStatus((prev) => new Map(prev).set(n, gate));
      }
    } catch {
      /* 网络抖动下保持原徽标，不伪装通过 */
    }
  }

  /** 多章编辑：导出选中章为一份 txt（本地拼，不写库） */
  async function batchExport() {
    const nums = [...multiSel].sort((a, b) => a - b);
    if (!nums.length) return;
    setMsg(`正在导出 ${nums.length} 章…`);
    try {
      const parts: string[] = [];
      for (const n of nums) {
        const r = await api.exportChapter(bookId, n);
        const t = chapters.find((c) => c.number === n)?.title || "";
        parts.push(`第${n}章 ${stripChapterNo(t)}\n\n${r.text.trim()}`);
      }
      const blob = new Blob([parts.join("\n\n\n")], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${book?.name || "book"}-选中${nums.length}章.txt`;
      a.click();
      URL.revokeObjectURL(url);
      setMsg(`已导出 ${nums.length} 章`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "批量导出失败");
    }
  }

  /** 多章编辑：批量删除（服务端逐章留 .bak 备份；逐章报结果，不静默吞错） */
  async function batchDelete() {
    const nums = [...multiSel].sort((a, b) => a - b);
    if (!nums.length) return;
    if (!(await appConfirm(`删除选中的 ${nums.length} 章（第 ${nums[0]}–${nums[nums.length - 1]} 章）？服务端会逐章留备份。`, {
      title: "删除多章",
      confirmText: "删除",
      tone: "danger",
    }))) return;
    let ok = 0;
    const failed: number[] = [];
    for (const n of nums) {
      try {
        await api.deleteChapter(bookId, n);
        ok++;
      } catch {
        failed.push(n);
      }
    }
    const left = await reloadChapters().catch(() => []);
    setMultiSel(new Set());
    setMultiMode(false);
    if (activeCh != null && nums.includes(activeCh)) {
      const next = left[0]?.number ?? null;
      if (next != null) void openChapter(next);
      else {
        setActiveCh(null);
        setText("");
        setDirty(false);
      }
    }
    setMsg(`已删除 ${ok} 章${failed.length ? `，失败 ${failed.length} 章（${failed.join(",")}）` : ""}`);
  }

  async function createChapterAt(n: number) {
    try {
      const r = await api.createChapter(bookId, n, "", "");
      await reloadChapters();
      // 建章后必须主动拉正文：只 setActiveCh 会让中间区停在“正在载入…”
      // （旧稿丢了，新文件明明是空的）。这里清掉上一章状态再 hydrate。
      const created = r.chapter.number ?? n;
      setActiveCh(created);
      setTextChapter(null);
      setText("");
      setDirty(false);
      setMode("write");
      setOutline(null);
      setAsset(null);
      await hydrateChapter(created);
      setMsg(`已新建第 ${created} 章`);
    } catch (e) {
      const text = e instanceof Error ? e.message : "新建章节失败";
      // 「第 N 章已存在」说明磁盘上有、列表没同步 → 必须重拉列表，否则用户看不见那章
      await reloadChapters().catch(() => undefined);
      setErr(
        text.includes("已存在")
          ? `${text}。已刷新章节列表，请在上面找第 ${n} 章。`
          : text,
      );
    }
  }

  /** 新建章节：取最小未占用章号 */
  async function createNextChapter() {
    const used = new Set(chapters.map((c) => c.number));
    let n = 1;
    while (used.has(n)) n += 1;
    await createChapterAt(n);
  }

  /** 在上方/下方插入：调服务端原子接口（一次请求完成重编号，不丢稿） */
  async function insertChapter(anchor: number, where: "above" | "below") {
    try {
      const r = await api.insertChapter(bookId, anchor, where);
      await reloadChapters();
      setActiveCh(r.inserted);
      setText("");
      setDirty(false);
      setMode("write");
      setMsg(`已插入第 ${r.inserted} 章（后续 ${r.shifted} 章顺延，正文全部保留）`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "插入章节失败");
      await reloadChapters().catch(() => undefined);
    }
  }

  async function renameActiveChapter() {
    if (activeCh == null) return;
    const cur = chapters.find((c) => c.number === activeCh);
    const name = await appPrompt("章节标题", cur?.title ?? "", {
      title: "重命名章节",
      confirmText: "保存",
      placeholder: "输入章节标题",
    });
    if (name === null) return;
    try {
      await api.updateChapter(bookId, activeCh, { title: name });
      await reloadChapters();
      setMsg("标题已保存");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "改名失败");
    }
  }

  async function deleteActiveChapter() {
    if (activeCh == null) return;
    const cur = chapters.find((c) => c.number === activeCh);
    if (!(await appConfirm(
      `确定删除「${cur?.title || `第${activeCh}章`}」？\n正文会移入「章节回收站」，可在 章节菜单 → 章节回收站 一键恢复。`,
      { title: "删除章节", confirmText: "删除", tone: "danger" },
    ))) return;
    try {
      const r = await api.deleteChapter(bookId, activeCh);
      await reloadChapters();
      setActiveCh(null);
      setText("");
      setTextChapter(null);
      setDirty(false);
      setMsg(`已删除第 ${r.deleted} 章，已进回收站（${r.backup || "仅索引"}）——可在 章节菜单 → 章节回收站 恢复`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除失败");
    }
  }

  async function showChapterVersions(n: number) {
    try {
      const r = await api.chapterVersions(bookId, n);
      if (!r.versions.length) { setMsg("本章暂无历史版本（每次保存会自动备份）"); return; }
      const lines = r.versions.map((v, i) => `${i + 1}. ${v.name} (${Math.round(v.size / 1024)}KB, ${v.mtime.slice(0, 19)})`);
      const pick = await appPrompt(
        `第 ${n} 章的历史版本（输入序号恢复，恢复前会备份当前版本）：\n${lines.join("\n")}\n\n输入序号：`,
        "",
        { title: `第 ${n} 章历史版本`, confirmText: "恢复", placeholder: "输入序号，例如 1" },
      );
      if (!pick) return;
      const idx = Number(pick) - 1;
      if (!Number.isInteger(idx) || idx < 0 || idx >= r.versions.length) {
        setErr("无效的序号"); return;
      }
      if (!(await appConfirm(`确认恢复到第 ${idx + 1} 个版本？当前版本会自动备份。`, {
        title: "恢复历史版本",
        confirmText: "恢复",
      }))) return;
      const rr = await api.restoreChapter(bookId, n, r.versions[idx].name);
      setText(rr.text);
      setDirty(false);
      setMsg(`已恢复：${rr.restored_from}（当前版本已备份）`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "版本历史读取失败");
    }
  }

  /** 通用 AI 文本处理（去AI味 / 生成标题）。结果先出对照弹窗，不自动写文件。 */
  async function runAiTextTask(kind: "deai" | "title") {
    if (activeCh == null) return;
    if (!text.trim()) { setErr("当前章节没有内容"); return; }
    const chapter = activeCh;
    setMsg(kind === "deai" ? "正在去AI味…" : "正在生成标题…");
    setGenRunning(true);
    try {
      const r = await api.aiTextTask(bookId, kind, text);
      if (activeChRef.current !== chapter) return;
      setAiTextReview({
        kind,
        chapter,
        original: kind === "deai" ? text : stripChapterNo(curCh?.title ?? ""),
        candidate: (r.text || "").trim(),
      });
      setMsg(kind === "deai" ? "已生成逐句对照，确认后再应用" : "已生成标题建议");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "AI 处理失败");
    } finally {
      setGenRunning(false);
    }
  }

  /** 应用去AI味逐句选择 / 采用标题。只有人点确认才改正文或标题。 */
  async function applyAiTextReview(next: string) {
    if (!aiTextReview) return;
    const { kind, chapter } = aiTextReview;
    if (kind === "title") {
      await api.updateChapter(bookId, chapter, { title: next });
      if (chapter === activeChRef.current) await reloadChapters();
      setMsg(`标题已更新为「${next}」`);
    } else {
      if (chapter !== activeChRef.current) {
        setAiTextReview(null);
        setErr("章节已切换，已取消本次去AI味应用");
        return;
      }
      setAiTextUndo(text);
      setText(next);
      setDirty(true);
      setMsg("已应用去AI味改动，改动未保存");
    }
    setAiTextReview(null);
  }

  function undoAiTextReview() {
    if (aiTextUndo == null) return;
    setText(aiTextUndo);
    setDirty(true);
    setMsg("已撤回去AI味改动（仍未保存）");
    setAiTextUndo(null);
  }

  /** 整书备份 / 恢复（豆包审查 G-P0：没有恢复入口不能交付） */
  async function showBookBackups() {
    // 审查 P2（#11）：原来是 window.prompt 手输 1/2/3，现在走可视弹窗
    setBackupOpen(true);
  }

  /** 文件↔索引对账（工具面板） */
  async function reindexBook() {
    try {
      setMsg("正在对账…");
      const r = await api.reindexBook(bookId);
      await reloadChapters();
      setMsg(r.note || "对账完成");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "对账失败");
    }
  }

  // 自动保存（设置面板可关/可调间隔）：只对「改过的正文」计时，走同一个 save()，
  // 因此仍带 base_md5 乐观锁——别人改过会 409，不会静默覆盖（P2 #9 的坑）。
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(() => {
    if (!prefs.save.auto || !dirty || activeCh == null) return;
    if (textChapter !== activeCh) return;  // 切换中不自动保存（P2-10）
    const ms = Math.max(1, prefs.save.minutes) * 60_000;
    const timer = window.setTimeout(() => {
      void saveRef.current();
    }, ms);
    return () => window.clearTimeout(timer);
  }, [prefs.save.auto, prefs.save.minutes, dirty, activeCh, text, textChapter]);

  /** 体检当前章：真跑机检并落 evidence（内测 P1-02）。
   *  原来只读 gate-status，永远「尚未机检」；现在把编辑区正文一起送去检。 */
  async function checkChapterGate() {
    if (activeCh == null) {
      setMsg("先选一章再做体检");
      return;
    }
    try {
      setMsg("体检中…");
      const r = await api.gateRun(bookId, activeCh, dirty ? text : undefined);
      if (!r.available) {
        setMsg(`没检出结果：${r.reason || "本章没有可检的正文"}`);
        return;
      }
      const miss: string[] = [];
      if (r.unavailable?.style) miss.push("无文风基准（文风项未检）");
      if (r.unavailable?.word_range) miss.push("无数字区间配置（区间项未检）");
      if (r.unavailable?.task_card) miss.push("无章纲卡（爽点落地未检）");
      const dur = typeof r.duration_ms === "number" ? ` · 耗时 ${Math.round(r.duration_ms)}ms` : "";
      const low = r.low_confidence ? ` · 正文 ${r.chars ?? "?"} 字，结论仅供参考` : "";
      setMsg(
        `体检完成：${r.verdict} · P0 ${r.p0} / P1 ${r.p1} / P2 ${r.p2}${dur}${low}` +
          (miss.length ? ` · ${miss.join("；")}` : "") +
          (r.evidence ? ` · 证据 ${r.evidence}` : ""),
      );
      // 章节行的检测徽标读 gateStatus（落盘后刷新，⟳ 才会从 0% 变 100%）
      await refreshGateFor(activeCh);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "体检失败");
    }
  }

  /** B-3：无文风基准时，允许用当前章正文一键建基准（有基准后文风项才真检） */
  async function seedStyleBaseline() {
    if (activeCh == null) {
      setMsg("先选一章");
      return;
    }
    if (baselineBusy) return;
    setBaselineBusy(true);
    setMsg("正在用本章建文风基准…");
    try {
      const r = await api.createStyleBaseline(bookId, activeCh, dirty ? text : undefined);
      setMsg(`已用第 ${activeCh} 章建文风基准（${r.chars} 字）`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "建文风基准失败");
    } finally {
      setBaselineBusy(false);
    }
  }

  /** 历史草稿：不需要当次生成的上下文也能重新预览/采纳 */
  async function toggleDrafts() {
    if (draftsOpen) {
      setDraftsOpen(false);
      return;
    }
    try {
      const r = await api.listDrafts(bookId);
      setDraftList(r.drafts);
      setDraftsOpen(true);
      setGenPanelOpen(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取草稿列表失败");
    }
  }

  /** 整书导出 md / txt（P1-01：后端落盘到下载目录，不再走浏览器下载——WebView2 会静默丢弃） */
  async function exportWholeBook(fmt: "md" | "txt") {
    try {
      setMsg(`正在导出整书 ${fmt.toUpperCase()}…`);
      setLastExport("");
      const r = await api.exportBookToDisk(bookId, fmt);
      const miss = r.missing_files?.length
        ? `（注意：${r.missing_files.length} 章缺文件，导出不完整）` : "";
      setLastExport(r.path);
      setMsg(`已导出 ${r.chapters} 章 / ${r.words} 字 → ${r.path}${miss}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "整书导出失败");
    }
  }

  async function exportActiveChapter() {
    if (activeCh == null) return;
    try {
      setLastExport("");
      const r = await api.exportChapterToDisk(bookId, activeCh);
      setLastExport(r.path);
      setMsg(`已导出 ${r.filename}（${r.words} 字）→ ${r.path}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "导出失败");
    }
  }

  /** 在资源管理器里定位刚导出的文件（打不开也不算失败，路径已经给用户了） */
  async function revealLastExport() {
    if (!lastExport) return;
    try {
      await api.revealPath(lastExport);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "打不开文件夹，请手动复制路径");
    }
  }

  const curCh = chapters.find((c) => c.number === activeCh);
  /** 编辑区正文确实属于当前章，才用实时字数（P2-10） */
  const curBelongs = textChapter !== null && textChapter === activeCh;

  // 阶段AU · P2 旁注：编辑区变动后防抖重算（只读机检，不写盘；开关默认开）
  useEffect(() => {
    if (!annotationsOn || activeCh == null || !curBelongs || !text.trim()) {
      setAnnotations([]);
      return;
    }
    const ch = activeCh;
    const snapshot = text;
    let alive = true;
    const timer = window.setTimeout(() => {
      api.manuscriptAnnotations(bookId, ch, snapshot)
        .then((res) => {
          if (alive && activeChRef.current === ch) setAnnotations(res.annotations ?? []);
        })
        .catch(() => {
          if (alive) setAnnotations([]);
        });
    }, 700);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [annotationsOn, activeCh, curBelongs, text, bookId]);

  const visibleAnnotations = useMemo(
    () => annotations.filter((a) => a.located !== false && a.pos_start >= 0 && a.pos_end > a.pos_start),
    [annotations],
  );
  // 右侧小标：每个 issue 只出一个（按首次出现位置排序），最多 12 个，避免遮正文
  const railAnnotations = useMemo(() => {
    const seen = new Set<number>();
    const out: ManuscriptAnnotation[] = [];
    for (const a of [...visibleAnnotations].sort((x, y) => x.pos_start - y.pos_start)) {
      if (seen.has(a.issue_index)) continue;
      seen.add(a.issue_index);
      out.push(a);
    }
    return out.slice(0, 12);
  }, [visibleAnnotations]);
  /**
   * 当前章字数：正文归属这一章时用编辑区实时值，否则回落到索引里的字数。
   * 所有显示（目录行 / 顶栏 / 提示条）都读它，切换瞬间不会再显示上一章的字数。
   */
  const curWords = useMemo(() => {
    if (curBelongs) return text.replace(/\s/g, "").length;
    return chapters.find((c) => c.number === activeCh)?.word_count ?? 0;
  }, [curBelongs, text, chapters, activeCh]);
  // 总字数：当前章用实时字数，其余用库里的。不然边写边看是 0，
  // 得保存后才跳数——用户会以为统计坏了。
  const totalWords = useMemo(
    () => chapters.reduce((s, c) => s + (curBelongs && c.number === activeCh ? curWords : c.word_count), 0),
    [chapters, activeCh, curWords, curBelongs],
  );
  const filteredChapters = useMemo(() => {
    const query = q.trim();
    const base = query
      ? chapters.filter((c) => {
          const title = stripChapterNo(c.title) || "未命名";
          return title.includes(query) || `第${c.number}章`.includes(query);
        })
      : chapters;
    return chapterSortDesc ? [...base].sort((a, b) => b.number - a.number) : base;
  }, [chapters, q, chapterSortDesc]);

  const activeChapterIndex = activeCh == null ? -1 : chapters.findIndex((c) => c.number === activeCh);
  const chapterPosition = activeChapterIndex >= 0 ? activeChapterIndex + 1 : 0;
  const chapterPositionPct = chapters.length
    ? Math.min(100, (chapterPosition / chapters.length) * 100)
    : 0;

  // 中栏：卡片优先，否则正文
  const showingCard =
    outline !== null ||
    asset !== null ||
    editorTarget !== null ||
    suspenseTarget !== null ||
    characterTarget !== null;

  /** 卷菜单（规格：旧稿目录侧栏规格 二节 —— 5 项）
   *  说明：卷是文件真源（outlines/卷弧_第N卷.md + 卷纲_第N卷.md）解析出来的，不是 DB 表；
   *  增删卷要改文件，涉及章号整体重排，风险高，暂不提供一键操作，给准确指引。 */
  const volMenuItems: MenuItem[] = [
    { kind: "item", key: "rename-vol", label: "重命名卷", icon: IconPen,
      onClick: () => setMsg("重命名卷：卷名来自 outlines/卷纲_第N卷.md 的标题行，改文件即生效") },
    { kind: "separator", key: "s1" },
    { kind: "item", key: "add-ch-vol", label: "添加章节到此卷", icon: IconPlus,
      onClick: () => void createNextChapter() },
    { kind: "item", key: "ins-vol-above", label: "在此卷上方插入新卷", icon: IconPlus,
      onClick: () => setMsg("插入新卷：需新建 outlines/卷弧_第N卷.md + 卷纲_第N卷.md（章号会整体顺延）") },
    { kind: "item", key: "ins-vol-below", label: "在此卷下方插入新卷", icon: IconPlus,
      onClick: () => setMsg("插入新卷：需新建 outlines/卷弧_第N卷.md + 卷纲_第N卷.md（章号会整体顺延）") },
    { kind: "separator", key: "s2" },
    { kind: "item", key: "del-vol", label: "删除此卷", icon: IconTrash, danger: true,
      onClick: () => setMsg("删除卷：需手动删除卷弧/卷纲文件，并处理该卷下章节（不提供一键删除）") },
  ];

  /** 设定加号三选项（规格：旧稿新设定弹窗规格 —— 新建设定/新建角色/新建悬念） */
  const newAssetMenuItems: MenuItem[] = [
    { kind: "item", key: "new-setting", label: "新建设定", icon: IconDoc,
      onClick: () => setEditorTarget({ asset: null, kind: "setting" }) },
    { kind: "item", key: "new-character", label: "新建角色", icon: IconPen,
      onClick: () => setCharacterTarget({ asset: null }) },
    { kind: "item", key: "new-suspense", label: "新建悬念", icon: IconInfo,
      onClick: () => setSuspenseTarget({ asset: null }) },
  ];

  /** 章节菜单（规格：旧稿目录侧栏规格 三节 —— 9 项 + 本章档案） */
  const chapterMenuItems: MenuItem[] = [
    { kind: "item", key: "rename-ch", label: "重命名章节", icon: IconPen,
      onClick: () => void renameActiveChapter() },
    { kind: "item", key: "gen-title", label: "生成章节标题", icon: IconDoc,
      onClick: () => void runAiTextTask("title") },
    { kind: "item", key: "ch-archive", label: "本章档案", icon: IconDoc,
      onClick: () => {
        if (activeCh != null) {
          const ch = chapters.find((c) => c.number === activeCh);
          openArchiveTab({ kind: "chapter", n: activeCh, label: `001-第${activeCh}章 ${ch?.title || "诈冒"}` });
        }
      } },
    { kind: "separator", key: "s3" },
    { kind: "item", key: "add-above", label: "在此章上方添加", icon: IconPlus,
      onClick: () => { if (activeCh != null) void insertChapter(activeCh, "above"); } },
    { kind: "item", key: "add-below", label: "在此章下方添加", icon: IconPlus,
      onClick: () => { if (activeCh != null) void insertChapter(activeCh, "below"); } },
    { kind: "separator", key: "s4" },
    { kind: "item", key: "deai", label: "去AI味", icon: IconSparkle,
      onClick: () => void runAiTextTask("deai") },
    // 「基准对比」接的是真判据：本章正文 vs 文风基准样本（engine style_guard 四项指纹）
    { kind: "item", key: "style-check", label: "基准对比（文风）", icon: IconSearch,
      onClick: () => { if (activeCh != null) setStyleOpen("style"); } },
    // 「AI 检测历史」数据源是书里真实的 evidence/*.json，全量列出
    { kind: "item", key: "gate-history", label: "AI 检测历史", icon: IconList,
      onClick: () => { if (activeCh != null) setGateHistoryOpen(true); } },
    { kind: "item", key: "export-txt", label: "导出本章 txt", icon: IconSave, badge: "免费",
      onClick: () => void exportActiveChapter() },
    { kind: "item", key: "versions", label: "版本历史 / 恢复", icon: IconDoc,
      onClick: () => { if (activeCh != null) void showChapterVersions(activeCh); } },
    // P2-13：删掉的章节进回收站，一键恢复（不是只留 .deleted 让用户人工翻）
    { kind: "item", key: "chapter-trash", label: "章节回收站", icon: IconTrash,
      onClick: () => setTrashOpen(true) },
    { kind: "separator", key: "s5" },
    { kind: "item", key: "del-ch", label: "删除章节", icon: IconTrash, danger: true,
      onClick: () => void deleteActiveChapter() },
  ];


  return (
    <div className="flex h-full flex-col bg-bg" data-immersive={immersive ? "1" : undefined}>
      {immersive && <span className="wb-exit-hint">全景沉浸 · Esc 退出</span>}
      {/* ========== 顶栏（旧稿：左作品名 / 中模式条 / 右状态） ========== */}
      <header className="wb-topbar flex h-topbar shrink-0 items-center gap-2 px-3 lg:px-4">
        {/* 左段：作品名（衬线，像书脊上的字） */}
        <Link
          to="/"
          className="group flex min-w-0 items-center gap-1.5 rounded-[7px] px-2 py-1 text-ink transition-colors hover:bg-line/40"
        >
          <span className="max-w-[16em] truncate font-serif text-[clamp(15px,0.2vw+12.3px,18px)] font-semibold tracking-[0.02em]">
            {book?.name ?? "…"}
          </span>
          <IconChevronDown size={14} className="shrink-0 text-ink-3 transition-transform group-hover:translate-y-[1px]" />
        </Link>
        <button className="topbar-btn" title="设置" onClick={() => setSettingsOpen(true)}>
          <IconGear size={16} />
        </button>
        <button className="topbar-btn" title="备份 / 恢复（整书）" onClick={() => void showBookBackups()}>
          <IconSave size={16} />
        </button>
        <button
          className="topbar-btn"
          title="全屏（再次点击退出）"
          onClick={() => {
            // WebView2 里 document.requestFullscreen 不生效（用户实测点了没反应），
            // 桌面壳通过 pywebview js_api 暴露原生窗口全屏；浏览器里退回标准 API。
            const native = (window as unknown as {
              pywebview?: { api?: { toggle_fullscreen?: () => Promise<boolean> } };
            }).pywebview?.api;
            if (native?.toggle_fullscreen) {
              void native.toggle_fullscreen().catch(() => setErr("全屏切换失败"));
              return;
            }
            if (document.fullscreenElement) void document.exitFullscreen();
            else
              void document
                .documentElement
                .requestFullscreen()
                .catch(() => setErr("当前环境不支持全屏（桌面版请用客户端窗口按钮）"));
          }}
        >
          <IconFullscreen size={15} />
        </button>

        {/* 中段：图标化模式条（关键）——窄屏只留图标，宽度不写死 */}
        <div className="ml-2 flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none]">
          {MODES.map((m) => {
            const Ico = m.icon;
            const on = mode === m.key;
            return (
              <button
                key={m.key}
                onClick={(e) => {
                  // 工具不是一个视图，是菜单（审查 P1 #3：原来看不出任何反应）
                  if (m.key === "tools") {
                    setToolsOpen((v) => !v);
                    return;
                  }
                  // 「模式」是下拉（旧稿实测 8 项），不是一个视图状态
                  if (m.key === "focus") {
                    if (mode === "focus") {
                      setMode("write");
                      return;
                    }
                    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                    setModeMenu((v) => (v ? null : { x: r.left, y: r.bottom + 6 }));
                    return;
                  }
                  setMode(m.key);
                  if (m.key !== "outline") setOutline(null);
                  if (m.key !== "assets") setAsset(null);
                }}
                className="mode-pill px-3"
                style={{
                  height: "calc(var(--topbar-h) - 16px)",
                  // 宽度按旧稿实测（82/110/82/112/82/82）；不写死会被内容压窄，
                  // 之前实测只有 66/92/66/83/66/66，一列按钮参差不齐。
                  minWidth: m.w,
                }}
                data-on={on}
                aria-label={m.label}
                aria-pressed={on}
              >
                <Ico size={14} />
                <span className="hidden xl:inline">{m.label}</span>
                {m.key === "tools" && <IconChevronDown size={11} className="hidden xl:block" />}
              </button>
            );
          })}
        </div>

        {/* 右段 */}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {msg && <span className="max-w-[24ch] truncate text-xs text-accent" title={msg}>{msg}</span>}
          {err && <span className="max-w-[24ch] truncate text-xs text-danger" title={err}>{err}</span>}
          {lastExport && (
            <button
              onClick={() => void revealLastExport()}
              className="btn-quiet shrink-0"
              title={lastExport}
            >
              打开所在文件夹
            </button>
          )}
          <GlassButton
            onClick={() => setStyleTplOpen(true)}
            className="topbar-btn"
            title="写法模板：这本书怎么写的风格约束"
          >
            <IconPen size={15} />
          </GlassButton>
          <GlassButton
            onClick={() => { setChatOpen((v) => !v); if (!chatOpen) setInspectorOpen(false); }}
            className="topbar-btn"
            on={chatOpen}
            title="AI 会话（读写全书 · 写逐条确认 · 可撤销）"
          >
            <IconSparkle size={15} />
          </GlassButton>
          <GlassButton
            onClick={() => { setInspectorOpen((v) => !v); if (!inspectorOpen) setChatOpen(false); }}
            className="topbar-btn"
            on={inspectorOpen}
            title="装配快照"
          >
            <IconChart size={15} />
          </GlassButton>
          <span className="topbar-mech mr-1 hidden items-center gap-1.5 md:inline-flex" title="本章字数">
            <span className="text-2xs tracking-[0.12em] text-ink-4">本章</span>
            <MechNumber value={curWords} unit="字" width={4} />
          </span>
          <button
            onClick={() => void save()}
            disabled={saving || activeCh == null}
            data-phase={savePhase}
            className="btn-primary ml-1 w-[104px]"
          >
            {savePhase === "saved" ? <IconCheck size={15} className="save-check" /> : <IconSave size={15} />}
            <span aria-live="polite">
              {savePhase === "saving" ? "保存中" : savePhase === "saved" ? "已保存" : "保存"}
            </span>
          </button>
        </div>
      </header>

      {/* ========== 中间：左栏 + 内容区（relative：窄屏右栏浮层用） ========== */}
      <div className="relative flex min-h-0 flex-1">
        {mode !== "focus" && (
          <aside className="wb-aside relative flex shrink-0 flex-col border-r border-line bg-sidebar" style={{ width: leftWidth }}>
            {/* 右边缘拖拽条：调整左栏宽度 */}
            <div
              className="absolute -right-1 top-0 z-20 h-full w-2 cursor-col-resize hover:bg-accent/60"
              title="拖动调整左栏宽度"
              onMouseDown={(e) => {
                // 不 preventDefault 会顺手选中侧栏文字：第二次按在同一条边上，
                // 浏览器会把它当成「拖动选中的文字」，mousemove 直接不派发，拖动像失效。
                e.preventDefault();
                leftDrag.current = true;
                document.body.style.cursor = "col-resize";
                document.body.style.userSelect = "none";
              }}
            />
            {/* Tab 行（旧稿：横向 tab，激活绿底） */}
            <div className="flex items-center gap-1 px-2 pt-2">
              {(
                [
                  ["assets", "设定", IconGrid],
                  ["outline", "章纲", IconMenu],
                  ["catalog", "目录", IconList],
                  ["search", "文档", IconDoc],
                ] as [Mode, string, (p: { size?: number }) => ReactElement][]
              ).map(([k, label, Ico]) => (
                <button
                  key={k}
                  onClick={() => setMode(k)}
                  title={label}
                  className="sidebar-tab flex-1 gap-1.5 whitespace-nowrap"
                  data-on={mode === k}
                >
                  <Ico size={15} />
                  {/* 左栏被拖窄时只留图标，避免「设/定」竖排 */}
                  <span className={leftWidth < 230 ? "hidden" : ""}>{label}</span>
                </button>
              ))}
            </div>

            {/* 搜索行 + 绿色加号：文档/章纲没有搜索语义，不摆一个假输入框 */}
            {mode !== "outline" && mode !== "search" && (
              <div className="flex items-center gap-2 px-3 py-2.5">
                <SearchField
                  className="flex-1"
                  value={mode === "assets" ? assetQ : q}
                  onChange={mode === "assets" ? setAssetQ : setQ}
                  placeholder={mode === "assets" ? "搜索设定…" : "搜索章节…"}
                  ariaLabel={mode === "assets" ? "搜索设定" : "搜索章节"}
                  inputRef={searchRef}
                />
                <button
                  className="plus-btn"
                  title={mode === "assets" ? "新建（设定/角色/悬念）" : "新建"}
                  aria-label={mode === "assets" ? "新建设定" : "新建章节"}
                  onClick={(e) => {
                    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                    if (mode === "assets") {
                      setMenu({ kind: "newasset", x: r.left - 150, y: r.bottom + 4 });
                    } else {
                      void createNextChapter();
                    }
                  }}
                >
                  <IconPlus size={16} />
                </button>
              </div>
            )}

            {/* 工具行：只在「目录」且已有章节时出现；空书只留搜索+新建，避免排序/删除是死键 */}
            {mode === "catalog" && chapters.length > 0 && (
            <div className="sidebar-tools">
              <button
                className="lbtn disabled:cursor-not-allowed disabled:opacity-40"
                title={
                  mode === "catalog"
                    ? `排序：${chapterSortDesc ? "章号倒序" : "章号正序"}（点击切换）`
                    : "排序只作用于「目录」的章节列表"
                }
                disabled={mode !== "catalog"}
                onClick={() => setChapterSortDesc((v) => !v)}
              >
                <IconSort size={13} />
                <span className={leftWidth < 316 ? "hidden" : ""}>排序</span>
              </button>
              <button className="lbtn" title="新建章节（接在最后一章后）" onClick={() => void createNextChapter()}>
                <IconPlus size={13} />
                <span className={leftWidth < 316 ? "hidden" : ""}>新建</span>
              </button>
              <button className="lbtn" title="全书档案" onClick={() => setWholeArchiveOpen(true)}>
                <IconDoc size={13} />
                <span className={leftWidth < 316 ? "hidden" : ""}>档案</span>
              </button>
              <button
                className="tool-btn sidebar-tools-sep"
                title="说明：文件即真源，章节存 chapters/第NN章.md；保存会留 .bak 版本，可在章节菜单「版本历史」恢复"
                aria-label="存储说明"
                onClick={(e) => {
                  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                  setStorageTip((v) => (v ? null : { x: r.left, y: r.bottom + 6 }));
                  setMsg("");
                }}
              >
                <IconInfo size={14} />
              </button>
              <button
                className="tool-btn hover:!text-danger"
                title={activeCh == null ? "先选择一章再删除" : "删除当前章节"}
                aria-label="删除当前章节"
                disabled={activeCh == null}
                onClick={() => void deleteActiveChapter()}
              >
                <IconTrash size={14} />
              </button>
              <button
                className="tool-btn"
                data-on={multiMode}
                title="多章编辑：勾选多章后批量导出/删除"
                aria-label="多章编辑"
                onClick={() => {
                  setMultiMode((v) => !v);
                  setMultiSel(new Set());
                }}
              >
                <IconCheck size={14} />
              </button>
            </div>
            )}

            {/* 列表区 */}
            <div className="min-h-0 flex-1 overflow-y-auto">
              {mode === "outline" ? (
                <div className="flex h-full flex-col overflow-hidden">
                  {/* 大纲视图切换：文件列表 / 卷弧地图 */}
                  <div className="mb-1 flex shrink-0 gap-1 px-2">
                    {(
                      [
                        ["files", "文件"],
                        ["arcmap", "卷弧"],
                      ] as ["files" | "arcmap", string][]
                    ).map(([k, label]) => (
                      <button
                        key={k}
                        onClick={() => setOutlineView(k)}
                        className={
                          "rounded px-2 py-1 text-2xs transition-colors " +
                          (outlineView === k
                            ? "bg-active font-medium text-accent"
                            : "text-ink-3 hover:bg-line/50")
                        }
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="min-h-0 flex-1">
                    {outlineView === "arcmap" ? (
                      <ArcMapPanel
                        bookId={bookId}
                        onOpenOutline={() => {
                          /* 生成后切回文件视图刷新 */
                          setOutlineView("files");
                        }}
                      />
                    ) : (
                      <OutlineBoard
                        bookId={bookId}
                        onOpenCard={(it) => {
                          // 卡片板条目 → 打开现有章纲卡详情（优先命中有真实 rel_path 的条目）
                          void (async () => {
                            let target = it;
                            try {
                              const ls = await api.listOutlines(bookId);
                              const hit = ls.items.find(
                                (x) => x.name.replace(/\.md$/, "") === it.name,
                              );
                              if (hit) target = hit;
                            } catch {
                              /* 用构造路径兜底 */
                            }
                            setOutline(target);
                            setAsset(null);
                            // 档案 tab 的渲染优先级高于卡片；打开章纲卡时先收掉档案 tab，
                            // 否则点卡像是“没反应”（第四轮 P1-E 实测）。
                            setArchiveTabs([]);
                            setActiveArchive(0);
                          })();
                        }}
                      />
                    )}
                  </div>
                </div>
              ) : mode === "assets" ? (
                <AssetsPanel
                  assets={assets}
                  counts={counts}
                  activeId={asset?.id ?? editorTarget?.asset?.id ?? suspenseTarget?.asset?.id ?? characterTarget?.asset?.id ?? null}
                  query={assetQ}
                  onQueryChange={setAssetQ}
                  onSelect={(a) => {
                    // 共享 canon md 的卡（设定/角色/伏笔）统一走只读全文编辑器。
                    // 角色/悬念专用编辑器只服务 characters.json / foreshadow.json
                    // 这类结构化数据，不能拿空表单去接 md 卡。
                    const rel = (a.rel_path || "").replace(/\\/g, "/");
                    const sharedMd = ["canon/设定.md", "canon/角色.md", "canon/伏笔.md"].includes(rel);
                    if (sharedMd) setEditorTarget({ asset: a, kind: a.kind });
                    else if (a.kind === "suspense") setSuspenseTarget({ asset: a });
                    else if (a.kind === "character") setCharacterTarget({ asset: a });
                    else setEditorTarget({ asset: a, kind: a.kind });
                  }}
                  onCreate={(kind) => {
                    if (kind === "suspense") setSuspenseTarget({ asset: null });
                    else if (kind === "character") setCharacterTarget({ asset: null });
                    else setEditorTarget({ asset: null, kind });
                  }}
                  onDelete={(a) => {
                    void (async () => {
                      try {
                        await api.deleteAsset(bookId, a.id);
                        if (asset?.id === a.id) setAsset(null);
                        await reloadAssets();
                      } catch (e) {
                        setErr(e instanceof Error ? e.message : "删除失败");
                      }
                    })();
                  }}
                  onRename={(a, name) => {
                    void (async () => {
                      try {
                        await api.updateAsset(bookId, a.id, { name });
                        await reloadAssets();
                      } catch (e) {
                        setErr(e instanceof Error ? e.message : "改名失败");
                      }
                    })();
                  }}
                />
              ) : mode === "search" ? (
                <DocsPanel
                  chapters={chapters}
                  assets={assets}
                  onOpenChapter={(n) => {
                    setMode("write");
                    void openChapter(n);
                  }}
                  onOpenDoc={(kind, target, label) => {
                    if (kind === "official") {
                      const name = target as string;
                      openArchiveTab({ kind: "official", name, label: name });
                    } else if (kind === "chapter" || kind === "timeline") {
                      const n = target as number;
                      const ch = chapters.find((c) => c.number === n);
                      openArchiveTab({
                        kind: "chapter", n,
                        label: label || `${String(n).padStart(3, "0")}-第${n}章 ${ch?.title || "未命名"}`,
                      });
                    } else {
                      const name = target as string;
                      openArchiveTab({ kind: "character", name, label: name });
                    }
                    setAsset(null);
                    setOutline(null);
                  }}
                />
              ) : !chaptersLoaded ? (
                <div className="px-3 py-4 text-xs text-ink-3" role="status" data-testid="chapters-loading">
                  <span className="loading-dots" aria-hidden><i /><i /><i /></span>
                  载入章节…
                </div>
              ) : chapterLoadError ? (
                <div className="px-3 py-4 text-xs text-danger" role="alert" data-testid="chapters-error">
                  {chapterLoadError}
                  <button
                    type="button"
                    onClick={() => setBookReloadKey((k) => k + 1)}
                    className="ml-2 text-accent underline underline-offset-2"
                  >
                    重试
                  </button>
                </div>
              ) : q.trim() && filteredChapters.length === 0 ? (
                <SearchEmpty
                  query={q.trim()}
                  hint="按章节标题或章号搜索，或换个更短的关键词"
                  onClear={() => setQ("")}
                />
              ) : (
                <>
                  {q.trim() && (
                    <div className="search-count-bar">
                      <span>
                        找到 <b>{filteredChapters.length}</b> 章
                      </span>
                      <button type="button" onClick={() => setQ("")}>
                        清除
                      </button>
                    </div>
                  )}
                  {/* 卷分组行（旧稿实测：228×38 / 16px） */}
                  <div className="group volume-row mt-1">
                    <button
                      onClick={() => setVolOpen((v) => !v)}
                      className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                      aria-expanded={volOpen || q.trim().length > 0}
                    >
                      <IconChevronDown
                        size={13}
                        className={"text-ink-3 transition-transform " + (volOpen || q.trim() ? "" : "-rotate-90")}
                      />
                      <span className="volume-title">第一卷</span>
                      <span className="ml-auto text-2xs mono-num text-ink-4">
                        {q.trim()
                          ? filteredChapters.length
                          : !chaptersLoaded || chapterLoadError
                            ? "—"
                            : chapters.length} 章
                      </span>
                    </button>
                    <button
                      onClick={(e) => {
                        const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                        setMenu({ kind: "vol", x: r.left, y: r.bottom + 2 });
                      }}
                      className="tool-btn shrink-0 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                      aria-label="卷操作：第一卷"
                      title="卷操作"
                    >
                      <IconMore size={13} />
                    </button>
                  </div>

                  {/* 章节行（旧稿实测：38.1 高 / 12px / 激活浅绿底 + 左竖条） */}
                  <div className="list-reveal" data-open={volOpen || q.trim().length > 0}>
                    <div className="list-reveal-inner">
                      <ul className="pb-3">
                      {filteredChapters.map((c) => (
                        <li key={c.id} className="group">
                          <div
                            className={
                              "chapter-row " +
                              (activeCh === c.number && !showingCard ? "row-active" : "") +
                              (multiSel.has(c.number) ? " bg-line/30" : "")
                            }
                          >
                            {multiMode && (
                              <input
                                type="checkbox"
                                checked={multiSel.has(c.number)}
                                onChange={() =>
                                  setMultiSel((prev) => {
                                    const next = new Set(prev);
                                    if (next.has(c.number)) next.delete(c.number);
                                    else next.add(c.number);
                                    return next;
                                  })
                                }
                                aria-label={`选择第${c.number}章`}
                                className="h-3.5 w-3.5 shrink-0 accent-[rgb(70,99,86)]"
                              />
                            )}
                            <button
                              onClick={() => {
                                if (multiMode) {
                                  setMultiSel((prev) => {
                                    const next = new Set(prev);
                                    if (next.has(c.number)) next.delete(c.number);
                                    else next.add(c.number);
                                    return next;
                                  });
                                } else void openChapter(c.number);
                              }}
                              className="flex min-w-0 flex-1 items-center gap-2 text-left"
                            >
                              <span className="shrink-0 text-2xs mono-num text-ink-4">
                                {String(c.number).padStart(2, "0")}
                              </span>
                              <span className="chapter-title flex-1 truncate">
                                {stripChapterNo(c.title) || "未命名"}
                              </span>
                              <span className="chapter-words shrink-0 mono-num">
                                {(c.number === activeCh ? curWords : c.word_count).toLocaleString()}
                              </span>
                              <GateBadge gate={gateStatus.get(c.number) ?? null} />
                            </button>
                            <button
                              onClick={(e) => {
                                const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                                setMenu({ kind: "ch", x: r.left, y: r.bottom + 2, ch: c.number });
                              }}
                              className="tool-btn shrink-0 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                              aria-label={`章节操作：第${c.number}章`}
                              title="章节操作"
                            >
                              <IconMore size={13} />
                            </button>
                          </div>
                        </li>
                      ))}
                      </ul>
                    </div>
                  </div>
                  {multiMode && (
                    <div
                      className="sticky bottom-0 z-10 mx-2 mb-2 flex items-center gap-1.5 rounded-lg px-2 py-1.5"
                      style={{
                        background: "rgb(250 247 241 / 0.96)",
                        backdropFilter: "blur(12px)",
                        WebkitBackdropFilter: "blur(12px)",
                        boxShadow: "0 6px 20px rgba(51,52,56,0.14), inset 0 1px 0 rgba(255,255,255,0.9)",
                      }}
                    >
                      <span className="text-2xs text-ink-2">已选 {multiSel.size}</span>
                      <button
                        className="lbtn !text-accent"
                        disabled={!multiSel.size}
                        onClick={() => void batchExport()}
                      >
                        导出选中
                      </button>
                      <button
                        className="lbtn"
                        style={{ color: "rgb(176 96 76)" }}
                        disabled={!multiSel.size}
                        onClick={() => void batchDelete()}
                      >
                        删除选中
                      </button>
                      <button
                        className="ml-auto text-2xs text-ink-3 hover:text-ink"
                        onClick={() => { setMultiMode(false); setMultiSel(new Set()); }}
                      >
                        退出多选
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* 侧栏下沿：本书位置与体量。没有目标值，不画“完成度”，只画当前位置 */}
            <div className="sidebar-foot" aria-label="本书位置">
              <div className="sidebar-foot-head">
                <span className="sidebar-foot-kicker">本书位置</span>
                <span className="sidebar-foot-position mono-num">
                  {!chaptersLoaded
                    ? "载入中…"
                    : chapterLoadError
                      ? "章节载入失败"
                      : chapterPosition > 0
                        ? `第 ${chapterPosition} / ${chapters.length} 章`
                        : "未选章节"}
                </span>
              </div>
              <div className="sidebar-foot-rail" aria-hidden="true">
                <span style={{ width: `${chapterPositionPct}%` }} />
              </div>
              <div className="sidebar-foot-meta">
                <span>
                  {!chaptersLoaded
                    ? "载入章节中…"
                    : chapterLoadError
                      ? "章节载入失败"
                      : `${chapters.length.toLocaleString()} 章 · ${totalWords.toLocaleString()} 字`}
                </span>
                <button type="button" onClick={() => setWholeArchiveOpen(true)} title="打开全书档案">
                  全书档案
                </button>
              </div>
            </div>
          </aside>
        )}

        {/* ========== 内容区（min-w-0：小屏允许压缩，正文靠 reading-area 自身限宽） ========== */}
        <main
          className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
          style={
            rightAsOverlay && (chatOpen || inspectorOpen) && mode !== "focus" && !showingCard
              ? { paddingBottom: "45dvh" }  // 底部抽屉让位，正文不被盖住
              : undefined
          }
        >
          {archiveTabs.length > 0 ? (
            <DocsWorkspace
              bookId={bookId}
              tabs={archiveTabs}
              active={activeArchive}
              onActivate={setActiveArchive}
              onClose={(i) => {
                setArchiveTabs((prev) => {
                  const next = prev.filter((_, j) => j !== i);
                  setActiveArchive((a) => Math.max(0, Math.min(a - (i < a ? 1 : 0), next.length - 1)));
                  return next;
                });
              }}
              onCloseAll={() => { setArchiveTabs([]); setActiveArchive(0); }}
              onAssetsChanged={() => void reloadAssets()}
            />
          ) : asset ? (
            <AssetCard
              bookId={bookId}
              asset={asset}
              onClose={() => setAsset(null)}
              onChanged={() => void reloadAssets()}
            />
          ) : outline ? (
            <OutlineCard bookId={bookId} item={outline} onClose={() => setOutline(null)} />
          ) : mode === "tasks" ? (
            <TaskListView bookId={bookId} />
          ) : mode === "structure" ? (
            <StructureView
              bookName={book?.name ?? ""}
              chapters={chapters}
              counts={counts}
              assets={assets}
            />
          ) : (
            <>
              {/* 正文头（旧稿：大号灰章号 + 章名 + 右侧图标文字按钮）
                  两行：上行「章号 + 章名」同一基线，下行「卷/字数/保存态 + 动作条」 */}
              <header className="chap-head reading-area">
                <div className="chap-line">
                  <span className="chap-no shrink-0" aria-hidden>
                    {activeCh != null ? String(activeCh).padStart(2, "0") : "--"}
                  </span>
                  <h1 className="chap-title">
                    {activeCh != null
                      ? stripChapterNo(curCh?.title) || "未命名"
                      : "未选择章节"}
                  </h1>
                </div>
                <div className="chap-rail">
                  <p className="chap-meta">
                    <span>第一卷</span>
                    <span aria-hidden>·</span>
                    <span className="mono-num">{(activeCh != null ? curWords : 0).toLocaleString()} 字</span>
                    <span aria-hidden>·</span>
                    <span className={dirty ? "text-[rgb(150_108_52)]" : ""}>
                      {dirty ? "有未保存修改" : saving ? "保存中…" : "已保存"}
                    </span>
                  </p>
                  <div className="flex flex-wrap items-center gap-1">
                    {/* Aa 排版：改 CSS 变量（字号/行距/段距/字距/缩进/行宽上限），localStorage 记忆 */}
                    <button
                      onClick={() => setTypoOpen(true)}
                      className="abtn"
                      title="排版设置（字号 / 行距 / 段距 / 字距 / 首行缩进 / 行宽上限）"
                      aria-label="排版设置"
                    >
                      <span className="font-serif text-[1.05em] font-semibold leading-none">Aa</span>
                    </button>
                  {/* P2 捉虫旁注开关（阶段AU · C3）：默认开，只在编辑态标旁注，不进正文/导出 */}
                  <button
                    onClick={() => setAnnotationsOn((v) => !v)}
                    disabled={activeCh == null}
                    aria-pressed={annotationsOn}
                    className={`abtn ${annotationsOn ? "!text-accent !font-medium" : ""}`}
                    title="显示/隐藏 P2 捉虫旁注（位置/道具瞬移、状态、数字等；只标位置不遮正文；点右侧小标看捉虫详情）"
                  >
                    捉虫旁注
                  </button>
                  {/* 文风检查：本章 vs 文风基准样本（engine style_guard 判据） */}
                  <button
                    onClick={() => setStyleOpen("style")}
                    disabled={activeCh == null}
                    className="abtn"
                    title="文风检查（本章正文与文风基准比句长/短句/文白/对白/AI味）"
                  >
                    <IconSearch size={13} />
                    文风检查
                  </button>
                  {/* AI 检测（阶段B）：本地词表红线 + 评分四档 + 死气指纹 + 改写复检（同一浮窗） */}
                  <button
                    onClick={() => setStyleOpen("deai")}
                    disabled={activeCh == null}
                    className="abtn"
                    title="AI 检测（去AI味：AI 腔词表红线 / 评分分档 / 死气指纹 / 改写复检对比）"
                    aria-label="AI 检测"
                  >
                    <IconSparkle size={13} />
                    AI 检测
                  </button>
                  <button
                    onClick={() => openAiReview()}
                    disabled={activeCh == null || aiReviewRunning}
                    className="abtn"
                    title="AI 审稿：按明确冲突/需作者确认/表达建议三类只读检查，点击条目定位正文"
                  >
                    <IconSparkle size={13} />
                    AI 审稿
                  </button>
                  <button
                    onClick={() => {
                      if (activeCh != null) {
                        const ch = chapters.find((c) => c.number === activeCh);
                        openArchiveTab({ kind: "chapter", n: activeCh, label: `第${activeCh}章 ${ch?.title || ""}` });
                      }
                    }}
                    disabled={activeCh == null}
                    className="abtn"
                    title="本章档案"
                  >
                    <IconDoc size={13} />
                    本章档案
                  </button>
                  <button
                    onClick={() => void runAiTextTask("deai")}
                    disabled={activeCh == null || genRunning}
                    className="abtn"
                    title="去AI味（只做减法，不改剧情）"
                  >
                    <IconSparkle size={13} />
                    去AI味
                  </button>
                  <button
                    onClick={openContinue}
                    disabled={activeCh == null}
                    className="abtn !text-accent !font-medium"
                    title="光标级定向续写（6 意图 + 多候选，人工确认插入）"
                  >
                    <IconPen size={13} />
                    续写本章
                  </button>
                  <button
                    onClick={() => {
                      setGenPanelOpen(true);
                      setGenResult(null);
                      setGenFullText(null);
                      setErr("");
                    }}
                    disabled={genRunning || activeCh == null}
                    className="tool-btn disabled:opacity-40"
                    title="整章生成 / 一键下一章（当前章出草稿；下一章自动修复并写入）"
                  >
                    <IconMore size={14} />
                  </button>
                  </div>
                </div>
              </header>

              {/* P1-04：模型未配置时，常驻一条可点的提示，不等到点生成才报错 */}
              {modelReady === false && (
                <div className="reading-area shrink-0 pb-0">
                  <div className="flex items-center gap-2 rounded-md bg-accent/10 px-3 py-1.5 text-[11px] text-ink-2" role="status">
                    <IconInfo size={12} className="shrink-0 text-accent" />
                    <span className="min-w-0 flex-1">
                      还没有可用的模型通道，生成会失败。填自己的 BaseURL / 模型 / Key，或本机 Ollama。
                    </span>
                    <button
                      onClick={() => setSettingsOpen(true)}
                      className="shrink-0 rounded px-1.5 py-0.5 text-accent transition-colors hover:bg-accent/10"
                    >
                      去配置
                    </button>
                  </div>
                </div>
              )}

              {/* 未保存草稿提示（P2-02）：强杀/崩溃后进书先说明，别让用户以为稿子没了 */}
              {draftNotice > 0 && (
                <div className="reading-area shrink-0 pb-0">
                  <div className="flex items-center gap-2 rounded-md bg-accent/10 px-3 py-1.5 text-[11px] text-ink-2">
                    <IconInfo size={12} className="shrink-0 text-accent" />
                    <span className="min-w-0 flex-1">
                      检测到 {draftNotice} 章有未保存的本地草稿（上次退出前写的）。点开对应章节会问你要不要恢复。
                    </span>
                    <button
                      onClick={() => setDraftNotice(0)}
                      className="flex shrink-0 items-center gap-0.5 rounded px-1 text-ink-3 transition-colors hover:bg-line/60 hover:text-ink"
                      title="知道了"
                    >
                      知道了
                      <IconClose size={11} />
                    </button>
                  </div>
                </div>
              )}

              {/* 超字数提示条（权威规格：超 3000 字提醒；淡底 + info SVG + 不再提醒） */}
              {prefs.view.showWordTip && curWords > 3000 && !wordTipClosed && (
                <div className="reading-area shrink-0 pb-0">
                  <div className="flex items-center gap-2 rounded-md bg-line/50 px-3 py-1.5 text-[11px] text-ink-2">
                    <IconInfo size={12} className="shrink-0 text-ink-3" />
                    <span className="min-w-0 flex-1">
                      本章已 {curWords.toLocaleString()} 字，超过单章 3,000 字偏长线（常规单章 2,000–4,000 字）。
                      20,000–40,000 字是<b className="font-medium">分卷体量</b>，与单章阈值不是一回事。
                    </span>
                    <button
                      onClick={() => {
                        localStorage.setItem("novel.wordtip.closed", "1");
                        setWordTipClosed(true);
                      }}
                      className="flex shrink-0 items-center gap-0.5 rounded px-1 text-ink-3 transition-colors hover:bg-line/60 hover:text-ink"
                      title="不再提醒"
                    >
                      不再提醒
                      <IconClose size={11} />
                    </button>
                  </div>
                </div>
              )}

              {/* 编辑提醒条（P2 标注层的落地版）：本地确定性统计，只提示不改文 */}
              {notesOpen && (
                <div className="reading-area mb-2 flex flex-wrap items-center gap-1.5 rounded-md bg-white/60 px-2.5 py-1.5 text-2xs text-ink-2">
                  {(() => {
                    const paras = text.replace(/\r\n/g, "\n").split(/\n+/).map((s) => s.trim()).filter(Boolean);
                    const longParas = paras.filter((p) => p.replace(/\s/g, "").length > 300).length;
                    const aiWords = ["不由得", "不禁", "仿佛", "宛若", "似乎", "微微", "淡淡", "缓缓", "静静", "轻轻", "一丝", "一抹", "深吸一口气", "嘴角勾起", "眼中闪过"];
                    const hits = aiWords
                      .map((w) => [w, (text.match(new RegExp(w, "g")) || []).length] as [string, number])
                      .filter(([, n]) => n > 0)
                      .sort((a, b) => b[1] - a[1])
                      .slice(0, 4);
                    const clean = text.replace(/\s/g, "");
                    const grams = new Map<string, number>();
                    for (let i = 0; i + 4 <= clean.length; i++) {
                      const g = clean.slice(i, i + 4);
                      if (/[，。！？…；：、“”"'’‘（）《》]/.test(g)) continue;
                      grams.set(g, (grams.get(g) || 0) + 1);
                    }
                    const rep = [...grams.entries()].filter(([, n]) => n >= 4).sort((a, b) => b[1] - a[1]).slice(0, 3);
                    return (
                      <>
                        <span className="text-ink-3">提醒</span>
                        {longParas > 0 ? (
                          <span className="rounded-full bg-[rgb(176_96_76/0.12)] px-2 py-0.5 text-[rgb(150_78_60)]">
                            超长段 {longParas}
                          </span>
                        ) : (
                          <span className="rounded-full bg-active px-2 py-0.5 text-accent">段落长度正常</span>
                        )}
                        {hits.length > 0 && (
                          <span className="rounded-full bg-[rgb(176_96_76/0.10)] px-2 py-0.5 text-[rgb(150_78_60)]">
                            AI 味词 {hits.map(([w, n]) => `${w}×${n}`).join(" ")}
                          </span>
                        )}
                        {rep.length > 0 && (
                          <span className="rounded-full bg-[rgb(70_99_86/0.10)] px-2 py-0.5 text-accent">
                            重复 4 字串 {rep.map(([g, n]) => `${g}×${n}`).join(" ")}
                          </span>
                        )}
                        {!hits.length && !rep.length && longParas === 0 && <span>无异常</span>}
                        <button
                          className="ml-auto text-ink-3 hover:text-ink"
                          onClick={() => setPolishTab("rhythm")}
                          title="打开节奏分析（段长分布 / 句长 / 对白占比）"
                        >
                          看节奏 →
                        </button>
                        <button className="text-ink-3 hover:text-ink" onClick={() => setNotesOpen(false)} aria-label="关闭提醒">
                          <IconClose size={11} />
                        </button>
                      </>
                    );
                  })()}
                </div>
              )}

              {/* 正文（限宽随视口弹性，16px / 行高 1.9，衬线）
                  高度用 flex 撑满：原来给 textarea 挂 min-h-full（min-height:100%），
                  父级是 flex 计算出的高度而不是显式 height，百分比解析不出来，
                  结果编辑框只有内容那三四行高，27" 屏上下面一大片空白。 */}
              <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
                <textarea
                  ref={editorRef}
                  value={text}
                  readOnly={!curBelongs}
                  onChange={(e) => {
                    if (!curBelongs) return;  // 切换中/加载中，不接受输入（P2-10）
                    const v = e.target.value;
                    setText(v);
                    setDirty(true);
                    setMsg("");
                    setSelMenu(null);
                    // 本地暂存（审查 P2 #8）：刷新/崩溃后能捞回来。
                    // 必须挂在 textChapter 上，不能挂 activeCh——否则会把上一章正文存成这一章的草稿。
                    if (textChapter != null) stashLocalDraft(textChapter, v);
                  }}
                  onMouseUp={captureSelection}
                  onKeyUp={captureSelection}
                  onScroll={() => setSelMenu(null)}
                  spellCheck={false}
                  placeholder={
                    activeCh == null
                      ? "在左侧选择章节开始写作…"
                      : !curBelongs
                        ? `正在载入第 ${activeCh} 章…`
                        : "这章还是空的，从第一句开始写。"
                  }
                  className="prose-read reading-area block min-h-0 w-full flex-1 resize-none overflow-y-auto bg-transparent pb-24 outline-none placeholder:text-ink-3"
                />
                {annotationsOn && curBelongs && visibleAnnotations.length > 0 && (
                  <AnnotationHighlightLayer
                    text={text}
                    annotations={visibleAnnotations}
                    activeIssue={debugFocus}
                    textareaRef={editorRef}
                  />
                )}
                {annotationsOn && curBelongs && railAnnotations.length > 0 && (
                  <div
                    className="pointer-events-none absolute right-1 top-2 z-[3] flex max-h-[calc(100%-1rem)] flex-col items-end gap-1 overflow-hidden"
                    role="toolbar"
                    aria-label="P2 捉虫旁注定位"
                  >
                    {railAnnotations.map((a, i) => (
                      <button
                        key={`${a.issue_index}-${i}`}
                        type="button"
                        onClick={() => {
                          setDebugFocus(a.issue_index);
                          setStyleOpen("debug");
                        }}
                        aria-label={`查看旁注 ${i + 1}：${a.kind}`}
                        title={`${a.kind}${a.hint ? ` · ${a.hint}` : ""}`}
                        className="pointer-events-auto flex h-4 min-w-4 items-center justify-center rounded-sm border px-1 text-[10px] leading-none"
                        style={{
                          borderColor: "rgb(164 67 80 / 0.55)",
                          background: debugFocus === a.issue_index
                            ? "rgb(246 232 233)"
                            : "rgb(254 252 247 / 0.94)",
                          color: "rgb(164 67 80)",
                        }}
                      >
                        {i + 1}
                      </button>
                    ))}
                  </div>
                )}
                {aiReviewItems.length > 0 && (
                  <ReviewHighlightLayer
                    text={text}
                    items={aiReviewItems}
                    activeIdx={aiReviewActive}
                    cats={aiReviewCats}
                    textareaRef={editorRef}
                  />
                )}
              </div>

              {/* 选中段浮动条：只给动作，不自动改文；点动作后进对照面板 */}
              {selMenu && (
                <div
                  className="fixed z-[66] flex items-center gap-1 rounded-md border border-line bg-paper px-1.5 py-1 shadow-lg"
                  style={{ left: selMenu.x, top: selMenu.y }}
                  onMouseDown={(e) => e.preventDefault()}
                  role="toolbar"
                  aria-label="选中段 AI 改写"
                >
                  <span className="shrink-0 px-1 text-2xs text-ink-3">选中 {selMenu.text.replace(/\s/g, "").length} 字</span>
                  {([
                    ["rewrite", "AI 改写"],
                    ["polish", "润色"],
                    ["compress", "压缩"],
                    ["expand", "扩写"],
                  ] as [SelectionRewriteMode, string][]).map(([m, label]) => (
                    <button
                      key={m}
                      className="rounded px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-accent-soft hover:text-accent"
                      onClick={() => openSelectionRewrite(m)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}

              {/* 生成结果面板（底部滑出） */}
              {genPanelOpen && (
                <div className="shrink-0 border-t border-line bg-sidebar px-6 py-3">
                  <div className="reading-area">
                    <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                      <span
                        className="min-w-0 flex-1 truncate whitespace-nowrap text-[13px] font-medium text-ink"
                        title={genRunning
                          ? `第 ${genChapter ?? activeCh} 章 · 正在生成…`
                          : genResult
                            ? `第 ${genChapter ?? activeCh} 章${genResult.autoAdopted ? "已自动写入正文" : "生成完成（下面是草稿正文，未进正文）"}`
                            : `整章生成${activeCh != null ? ` · 第 ${activeCh} 章` : ""}`}
                      >
                        {genRunning
                          ? `第 ${genChapter ?? activeCh} 章 · 正在生成…`
                          : genResult
                            ? `第 ${genChapter ?? activeCh} 章${genResult.autoAdopted ? "已自动写入正文" : "生成完成（下面是草稿正文，未进正文）"}`
                            : `整章生成${activeCh != null ? ` · 第 ${activeCh} 章` : ""}`}
                      </span>
                      {genChapter != null && genChapter !== activeCh && (
                        <span className="shrink-0 whitespace-nowrap rounded bg-line/60 px-1.5 py-0.5 text-2xs text-ink-2">
                          结果属于第 {genChapter} 章，不是当前章
                        </span>
                      )}
                      <div className="ml-auto flex shrink-0 items-center gap-2">
                        <button
                          onClick={() => void toggleDrafts()}
                          className="whitespace-nowrap rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                          title="磁盘上的历史草稿，可重新采纳"
                        >
                          历史草稿{draftsOpen ? " ▲" : ""}
                        </button>
                        <button
                          onClick={() => {
                            setGenPanelOpen(false);
                            setGenResult(null);
                            setGenFullText(null);
                          }}
                          className="shrink-0 text-ink-3 hover:text-ink"
                          aria-label="关闭"
                        >
                          <IconClose size={14} />
                        </button>
                      </div>
                      {/* 生成中：进度单独一行，避免默认窗口宽度下标题/按钮被挤成两行 */}
                      {genRunning && genProgress && (
                        <div className="flex w-full min-w-0 items-center gap-2">
                          <span className="shrink-0 whitespace-nowrap text-xs text-ink-3">
                            {genProgress.step} · {genProgress.pct}%
                          </span>
                          <div className="h-1 min-w-0 flex-1 overflow-hidden rounded-full bg-line/60">
                            <div
                              className="h-full rounded-full transition-[width]"
                              style={{ width: `${genProgress.pct}%`, background: "rgb(52 84 71)" }}
                            />
                          </div>
                          {genTaskId && (
                            <button
                              onClick={() => void cancelGenerate()}
                              disabled={cancelRequested}
                              className="shrink-0 whitespace-nowrap rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
                            >
                              {cancelRequested ? "取消中…" : "取消"}
                            </button>
                          )}
                        </div>
                      )}
                      {genResult && (
                        <div className="flex w-full flex-wrap items-start gap-2">
                          <span className="whitespace-nowrap text-xs text-ink-3">
                            {genResult.words} 字 · {genResult.model}
                          </span>
                          {genResult.autoAdopted && (
                            <span className="whitespace-nowrap rounded bg-accent/10 px-1.5 py-0.5 text-2xs text-accent">
                              已自动写入正文
                            </span>
                          )}
                          {genResult.needsAttention && (
                            <span className="whitespace-nowrap rounded bg-[rgb(246_232_233)] px-1.5 py-0.5 text-2xs text-danger">
                              仍有 P1，待人工复核
                            </span>
                          )}
                          {!!genResult.repairRounds && (
                            <span className="whitespace-nowrap text-2xs text-ink-3">
                              自动修复 {genResult.repairHistory?.filter((h) => h.ok).length ?? 0}/{genResult.repairRounds} 轮
                            </span>
                          )}
                          <div className="grid min-w-[300px] flex-1 grid-cols-2 gap-1.5 text-2xs" data-testid="quality-two-track">
                            <div className="rounded-[5px] bg-well/55 px-2 py-1.5">
                              <div className="text-ink-3">LLM 质检</div>
                              <div className={genResult.pass ? "text-accent" : "text-danger"}>
                                {genResult.pass ? "通过" : "未通过"} · P1 {genResult.p1 ?? "?"} · P2 {genResult.p2 ?? 0}
                              </div>
                            </div>
                            <div className="rounded-[5px] bg-well/55 px-2 py-1.5">
                              <div className="text-ink-3">机检 gates</div>
                              {(() => {
                                const g = genResult.gates;
                                if (!g) return <div className="text-ink-3">未返回</div>;
                                const pc = (g.results?.positive_check ?? {}) as {
                                  result?: { level?: string }[];
                                };
                                const items = Array.isArray(pc.result) ? pc.result : [];
                                const p1 = Number(genResult.machineP1 ?? g.effective_p1 ?? items.filter((i) => String(i.level).toUpperCase() === "P1").length);
                                const p2 = Number(genResult.machineP2 ?? g.p2_gate ?? items.filter((i) => String(i.level).toUpperCase() === "P2").length);
                                return (
                                  <div className={p1 > 0 ? "text-danger" : "text-accent"}>
                                    {g.verdict_cn || g.verdict || "已运行"} · P1 {p1} · P2 {p2}
                                  </div>
                                );
                              })()}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>

                    {/* 历史草稿列表（刷新后仍能找回磁盘上的草稿） */}
                    {draftsOpen && (
                      <div className="mb-2 max-h-40 overflow-y-auto rounded border border-line">
                        {draftList.length === 0 ? (
                          <p className="px-2 py-2 text-2xs text-ink-3">
                            还没有草稿。先生成一章会在这里留下记录。
                          </p>
                        ) : (
                          <ul>
                            {draftList.slice(0, 20).map((d) => (
                              <li key={d.name} className="flex items-center gap-2 border-b border-line/60 px-2 py-1 last:border-0">
                                <span className="truncate text-2xs text-ink-2" title={d.name}>{d.name}</span>
                                <span className="ml-auto shrink-0 text-2xs text-ink-3">
                                  {new Date(d.created).toLocaleString().slice(5, 16)}
                                </span>
                                <button
                                  onClick={() => {
                                  setAdoptTarget({ name: d.name, chapter: draftChapterOf(d.name) ?? activeCh });
                                  setDraftsOpen(false);
                                }}
                                  className="shrink-0 rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                                >
                                  采纳
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}

                    {/* 生成前：指令输入（留空按章纲卡写） */}
                    {!genRunning && !genResult && (
                      <div className="mb-1">
                        <textarea
                          value={genInstruction}
                          onChange={(e) => setGenInstruction(e.target.value)}
                          rows={2}
                          placeholder="这一章要写什么？留空则按章纲卡/设定写。例：主角在夜市摆摊遇到老同学，口语化，结尾留钩子"
                          className="w-full resize-none rounded-md border border-line bg-paper px-3 py-2 text-[13px] leading-relaxed text-ink outline-none placeholder:text-ink-3 focus:border-accent/40"
                        />
                        <div className="mt-2 flex flex-wrap items-center gap-3">
                          <button
                            onClick={() => void runGenerate(genInstruction.trim())}
                            disabled={activeCh == null || !curBelongs}
                            title={curBelongs ? "" : "等这一章正文加载完再生成"}
                            className="rounded-md bg-accent px-3 py-1 text-xs text-white hover:opacity-90 disabled:opacity-40"
                          >
                            开始生成
                          </button>
                          <label className="flex items-center gap-1.5 text-2xs text-ink-2">
                            <input
                              type="checkbox"
                              checked={sceneSim}
                              onChange={(e) => setSceneSim(e.target.checked)}
                              disabled={genRunning}
                              className="h-3 w-3 accent-[var(--accent)]"
                            />
                            多角色场景模拟（默认开）
                          </label>
                          <button
                            onClick={() => void runGenerateNext(genInstruction.trim())}
                            disabled={genRunning}
                            title="自动定位下一章：生成 → 自动修 2 轮 → 质检/机检 → 写入正文；下一章已有正文时不会覆盖"
                            className="rounded-md border border-accent/40 px-3 py-1 text-xs text-accent hover:bg-accent/10 disabled:opacity-40"
                          >
                            一键下一章（自动写入）
                          </button>
                          <span className="text-2xs text-ink-3">
                            「开始生成」只出草稿；「一键下一章」质检后自动写入
                          </span>
                        </div>
                      </div>
                    )}

                    {genResult?.summary && (
                      <p className="mb-2 text-xs leading-relaxed text-ink-2">{genResult.summary}</p>
                    )}

                    {/* 机检闸门结果（engine 判据） */}
                    {genResult?.gates && (
                      <div className="mb-2 flex flex-wrap items-center gap-2 text-2xs text-ink-3">
                        <span className="font-medium text-ink-2">机检：</span>
                        {(() => {
                          const pc = (genResult.gates.results?.positive_check ?? {}) as {
                            ok?: boolean;
                            result?: { level?: string; kind?: string; detail?: string }[];
                          };
                          const items = Array.isArray(pc.result) ? pc.result : [];
                          const p1 = items.filter((i) => String(i.level).toUpperCase() === "P1").length;
                          const sg = (genResult.gates.results?.style_guard ?? {}) as {
                            ok?: boolean;
                            skipped?: boolean;
                            status?: string;
                          };
                          const wr = (genResult.gates.results?.word_range ?? {}) as {
                            drift_count?: number;
                            status?: string;
                            available?: boolean;
                          };
                          const fq = (genResult.gates.results?.fanqie ?? {}) as {
                            result?: { level?: string; kind?: string; detail?: string }[];
                            p2?: number;
                          };
                          const fqItems = Array.isArray(fq.result) ? fq.result : [];
                          const styleMissing = !sg.ok || sg.skipped === true || sg.status === "unavailable";
                          const rangeMissing = wr.status === "unavailable" || wr.available === false;
                          return (
                            <>
                              <span className={p1 > 0 ? "text-danger" : "text-accent"}>
                                正判据 {items.length} 条{p1 > 0 ? `（P1 ${p1}）` : ""}
                              </span>
                              <span className={styleMissing ? "text-ink-3" : "text-accent"}>
                                文风{styleMissing ? "未配置" : "已检"}
                              </span>
                              {styleMissing && activeCh != null && (
                                <button
                                  type="button"
                                  onClick={() => void seedStyleBaseline()}
                                  disabled={baselineBusy}
                                  className="rounded px-1 py-0.5 text-2xs text-accent underline decoration-dotted hover:bg-accent/10"
                                >{baselineBusy ? "建基准中…" : "用本章建基准"}</button>
                              )}
                              <span className={rangeMissing ? "text-ink-3" : wr.drift_count ? "text-danger" : "text-accent"}>
                                {rangeMissing ? "区间未配置" : `区间漂移 ${wr.drift_count ?? 0}`}
                              </span>
                              <span className={fqItems.length > 0 ? "text-ink-2" : "text-accent"}>
                                番茄必查 {fqItems.length > 0 ? `P2×${fqItems.length}` : "通过"}
                              </span>
                              {(genResult.gates.problems?.length ?? 0) > 0 && (
                                <span className="text-danger">
                                  异常：{(genResult.gates.problems ?? []).join("；")}
                                </span>
                              )}
                            </>
                          );
                        })()}
                      </div>
                    )}

                    {!!genResult?.issues?.length && (
                      <ul className="mb-2 max-h-[110px] space-y-1 overflow-y-auto">
                        {genResult.issues.map((it, i) => (
                          <li key={i} className="text-2xs leading-relaxed text-ink-2">
                            <span className="mr-1 text-ink-3">[{it.level}]</span>
                            {it.why}
                          </li>
                        ))}
                      </ul>
                    )}

                    {/* 草稿正文预览：生成完就能看到写了什么，不用去翻 json 文件 */}
                    {(genResult?.preview || genFullText) && (
                      <div className="mb-2 rounded-md border border-line bg-paper/70">
                        <div className="flex items-center gap-2 border-b border-line/70 px-3 py-1.5 text-2xs text-ink-3">
                          <span className="font-medium text-ink-2">草稿正文</span>
                          <span>{genResult?.words ?? 0} 字</span>
                          <span>{genResult?.model}</span>
                          <button
                            onClick={() => (genFullText ? setGenFullText(null) : void loadDraftFull())}
                            className="ml-auto text-ink-2 underline decoration-line underline-offset-2 hover:text-ink"
                          >
                            {genLoadingFull ? "读取中…" : genFullText ? "收起" : "查看全文"}
                          </button>
                        </div>
                        <div className="reading-area max-h-[220px] overflow-y-auto whitespace-pre-wrap px-3 py-2 text-[13px] leading-[1.9] text-ink">
                          {genFullText ?? genResult?.preview}
                          {!genFullText && (genResult?.words ?? 0) > 800 && (
                            <span className="text-ink-3">…（已截断，点「查看全文」看完整）</span>
                          )}
                        </div>
                      </div>
                    )}

                    {genResult?.draft && (
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => {
                            setAdoptTarget({
                              name: genResult.draft!,
                              chapter: genChapter ?? draftChapterOf(genResult.draft!) ?? activeCh,
                            });
                          }}
                          className="rounded-md bg-accent px-3 py-1 text-xs text-white hover:opacity-90"
                        >
                          采纳进正文
                        </button>
                        <span className="text-2xs text-ink-3">{genResult.draft}</span>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </main>

        {/* 右栏：AI 会话（照旧稿）与装配快照互斥，专注模式全隐藏；
            窗口 <1180 改成浮层，避免把正文挤成竖排 */}
        {chatOpen && mode !== "focus" && !showingCard && (
          <div
            className={
              rightAsOverlay
                ? // 审查 P2（#9）：911 宽下侧栏浮层会盖掉约 42% 正文。
                  // 窄屏改成底部抽屉（占下半屏），正文上半屏完整可读。
                  "absolute inset-x-0 bottom-0 z-30 h-[45dvh] w-full overflow-hidden border-t border-line shadow-[0_-8px_24px_rgba(0,0,0,0.10)]"
                : "relative shrink-0"
            }
          >
            <ChatPanel
              bookId={bookId}
              chapter={chapters.length > 0 ? activeCh : null}
              draftText={text}
              seed={chatSeed}
              widthOverride={rightAsOverlay ? "100%" : undefined}
              onClose={() => setChatOpen(false)}
              onDraftChanged={(t) => { setText(t); setDirty(false); }}
              onAssetChanged={() => void reloadAssets()}
            />
          </div>
        )}
        {inspectorOpen && !chatOpen && mode !== "focus" && !showingCard && (
          <aside
            className={
              "flex flex-col overflow-hidden border-line bg-sidebar " +
              (rightAsOverlay
                ? "absolute inset-x-0 bottom-0 z-30 h-[45dvh] w-full border-t shadow-[0_-8px_24px_rgba(0,0,0,0.10)]"
                : "relative shrink-0 border-l")
            }
            style={rightAsOverlay ? undefined : { width: rightWidth }}
          >
            <div className="px-4 pt-4">
              <h3 className="mb-3 text-[13px] font-medium text-ink">装配快照</h3>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
              <ContextPanel bookId={bookId} chapter={activeCh} />
            </div>
          </aside>
        )}
      </div>

      {/* ========== 底栏 32px（规格：旧稿目录侧栏规格 底部状态栏）
          三段：左(头像/工具) | 中(章节状态·体检) | 右(写作诊断·总字数) ========== */}
      <footer
        className={`${bottomHidden || !prefs.view.showBottom ? "hidden" : "flex"} statusbar shrink-0`}
        style={{ display: bottomHidden || !prefs.view.showBottom ? "none" : "flex" }}
      >
        <span className="text-ink-3">{user.display_name || user.username}</span>
        <span className="h-3 w-px bg-line" aria-hidden />
        {/* 中段：状态点 + 章节信息 + 体检 */}
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="inline-block h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
          <span className="truncate">
            {activeCh != null
              ? `第${activeCh}章 ${stripChapterNo(curCh?.title)}`
              : "未选择章节"}
          </span>
          {activeCh != null && (
            <span className="mono-num shrink-0 text-ink-4">
              {curWords.toLocaleString()} 字
            </span>
          )}
        </span>
        <button
          className="bbtn"
          title="体检（用引擎判据检查当前章）"
          disabled={activeCh == null}
          onClick={() => void checkChapterGate()}
        >
          <IconSearch size={11} />体检
        </button>
        {dirty && <span className="text-danger">未保存</span>}

        {/* 右段：写作诊断（显示质检结果）· 总字数 */}
        <span className="ml-auto flex items-center gap-2">
          <button
            className="bbtn"
            title="写作诊断：查看上次生成/质检的结果"
            disabled={!genResult && !genRunning}
            onClick={() => setGenPanelOpen((v) => !v)}
          >
            <IconCheck size={11} />
            写作诊断 {genResult ? (genResult.pass ? "通过" : "未通过") : 0}
          </button>
          <span className="flex items-center gap-1 text-ink-4">
            <IconDoc size={11} />
            <IconChevronDown size={11} />
          </span>
          {prefs.view.showWords && (
            <span className="flex items-center gap-1">
              总字数 <MechNumber value={totalWords} unit="字" width={5} />
              <IconChevronDown size={11} className="text-ink-4" />
            </span>
          )}
        </span>
      </footer>

      {/* 设定悬浮编辑卡（旧稿「新设定」弹窗规格） */}
      {editorTarget && (
        <AssetEditor
          key={editorTarget.asset?.id ?? `new-${editorTarget.kind ?? "setting"}`}
          bookId={bookId}
          asset={editorTarget.asset}
          initialKind={editorTarget.kind}
          onClose={() => setEditorTarget(null)}
          onSaved={() => void reloadAssets()}
          onHandoff={(t) => {
            // 中栏若正展示资产卡，右侧会话会被 showingCard 挡住 → 先收卡，悬浮编辑器保留
            setAsset(null);
            setChatSeed({ text: t, at: Date.now() });
            setInspectorOpen(false);
            setChatOpen(true);
          }}
          onUpgrade={() => {
            setEditorTarget(null);
            setUsageOpen(true);
          }}
        />
      )}

      {/* 悬念专用悬浮卡（旧稿「新建悬念」弹窗：阶段/强度/埋设/回收章节） */}
      {suspenseTarget && (
        <SuspenseEditor
          key={suspenseTarget.asset?.id ?? "new-suspense"}
          bookId={bookId}
          asset={suspenseTarget.asset}
          onClose={() => setSuspenseTarget(null)}
          onSaved={() => void reloadAssets()}
          onHandoff={(t) => {
            setAsset(null);
            setChatSeed({ text: t, at: Date.now() });
            setInspectorOpen(false);
            setChatOpen(true);
          }}
          onUpgrade={() => {
            setSuspenseTarget(null);
            setUsageOpen(true);
          }}
        />
      )}

      {/* 角色专用悬浮卡（旧稿「新建角色」弹窗：定位/外貌/身世/多值字段/AI可见性） */}
      {characterTarget && (
        <CharacterEditor
          key={characterTarget.asset?.id ?? "new-character"}
          bookId={bookId}
          asset={characterTarget.asset}
          onClose={() => setCharacterTarget(null)}
          onSaved={() => void reloadAssets()}
          onHandoff={(t) => {
            setAsset(null);
            setChatSeed({ text: t, at: Date.now() });
            setInspectorOpen(false);
            setChatOpen(true);
          }}
          onUpgrade={() => {
            setCharacterTarget(null);
            setUsageOpen(true);
          }}
        />
      )}

      {/* 全书档案弹窗（目录工具行：现状/随章变化/数值 3 tab） */}
      {wholeArchiveOpen && (
        <WholeArchivePanel
          bookId={bookId}
          onClose={() => setWholeArchiveOpen(false)}
          onChanged={() => void reloadAssets()}
        />
      )}

      {/* 设置面板（不同 agent 用不同模型） */}
      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} />}

      {/* 写法模板（已有书改 bible/风格范式.md，只影响后续生成） */}
      {book && styleTplOpen && (
        <StylePanel
          book={book}
          onClose={() => setStyleTplOpen(false)}
          onSaved={(b) => { setBook(b); setMsg("写法已更新，下一章生效"); }}
        />
      )}

      {/* 备份 / 恢复（审查 P2 #11：可视弹窗替代 window.prompt） */}
      {backupOpen && (
        <BackupPanel
          bookId={bookId}
          bookName={book?.name ?? ""}
          onClose={() => setBackupOpen(false)}
          onRestored={() => void reloadChapters()}
          onExport={(fmt) => {
            setBackupOpen(false);
            void exportWholeBook(fmt);
          }}
        />
      )}

      {usageOpen && <UsagePanel onClose={() => setUsageOpen(false)} />}

      {/* 工具面板：照旧稿「创作小工具」三分组（资料与规划 / 质量与检测 / 安全与备份）
          只放我方真有动作的项：没有的能力不摆出来，不做死按钮。 */}
      {toolsOpen && (
        <div className="scrim z-40 flex items-center justify-center p-3" onClick={() => setToolsOpen(false)}>
          <div
            className="dlg flex w-[min(520px,calc(100vw-24px))] flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-label="创作小工具"
            style={{ maxHeight: "min(680px, 88vh)" }}
          >
            <EscToClose onClose={() => setToolsOpen(false)} />
            <div className="dlg-head">
              <h3 className="dlg-title">创作小工具</h3>
              <span className="dlg-sub">全部在本地执行</span>
              <button className="tool-btn ml-auto" onClick={() => setToolsOpen(false)} aria-label="关闭">
                <IconClose size={15} />
              </button>
            </div>
            <div className="dlg-body tool-sheet min-h-0 flex-1 overflow-y-auto p-2">
              {(
                [
                  [
                    "资料与规划",
                    [
                      ["文档", () => setMode("search")],
                      ["全书档案", () => setWholeArchiveOpen(true)],
                      ["大纲与卷弧", () => setMode("outline")],
                    ],
                  ],
                  [
                    "质量与检测",
                    [
                      ["写作诊断", () => {
                        setChatSeed({
                          text: "诊断当前章质量：开篇抓力、冲突与节奏、爽点密度、章末钩子、人物言行、与章纲设定是否矛盾。只诊断，不改任何文件。",
                          at: Date.now(),
                        });
                        setInspectorOpen(false);
                        setChatOpen(true);
                      }],
                      ["全书体检", () => void checkChapterGate()],
                      ["节奏分析", () => setPolishTab("rhythm")],
                      ["投稿合规检查", () => setPolishTab("compliance")],
                      ["一键网文排版", () => setPolishTab("format")],
                      ["悬念一览", () => { setMode("assets"); setAsset(null); }],
                    ],
                  ],
                  [
                    "安全与备份",
                    [
                      ["本地存稿箱", () => void toggleDrafts()],
                      ["备份 / 恢复（整书）", () => setBackupOpen(true)],
                      ["导出整书 Markdown", () => void exportWholeBook("md")],
                      ["导出整书纯文本", () => void exportWholeBook("txt")],
                      ["重新对账（文件↔索引）", () => void reindexBook()],
                      ["模型与 AI 设置", () => setSettingsOpen(true)],
                      ["用量统计", () => setUsageOpen(true)],
                    ],
                  ],
                ] as [string, [string, () => void][]][]
              ).map(([group, items]) => (
                <section key={group} className="mb-2 last:mb-0">
                  <p className="tool-group">{group}</p>
                  {items.map(([label, act]) => (
                    <button
                      key={label}
                      onClick={() => {
                        setToolsOpen(false);
                        act();
                      }}
                      className="menu-item tool-item"
                    >
                      {label}
                    </button>
                  ))}
                </section>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 光标级定向续写悬浮面板（借鉴 AI-Novel 6 意图 + 多候选，人工确认插入） */}
      {continueOpen && activeCh != null && (
        <ContinuePanel
          bookId={bookId}
          chapter={activeCh}
          text={text}
          cursor={continueCursor}
          onInsert={insertContinue}
          onClose={() => setContinueOpen(false)}
        />
      )}

      {/* 写作治理（P2）：排版 / 节奏 / 合规，纯本地计算，应用只改编辑区 */}
      {polishTab && activeCh != null && (
        <PolishPanel
          tab={polishTab}
          onTab={setPolishTab}
          text={text}
          title={stripChapterNo(curCh?.title) || ""}
          onApply={(next) => setText(next)}
          onClose={() => setPolishTab(null)}
        />
      )}

      {/* 选中段改写：对照原文/候选，只有「采用」才替换选区 */}
      {rwOpen && (
        <SelectionRewritePanel
          mode={rwMode}
          onMode={changeRewriteMode}
          selected={rwSelected}
          candidate={rwCandidate}
          instruction={rwInstruction}
          onInstruction={setRwInstruction}
          onRun={() => void runSelectionRewrite(rwMode, rwSelected, rwStart, rwEnd, rwInstruction)}
          onApply={applySelectionRewrite}
          onClose={() => setRwOpen(false)}
          running={rwRunning}
          error={rwError}
        />
      )}

      {/* AI 文本处理（去AI味/标题）：逐句对照，人点应用才改正文/标题；不用原生 confirm */}
      {aiTextReview && (
        <AiTextReviewDialog
          kind={aiTextReview.kind}
          original={aiTextReview.original}
          candidate={aiTextReview.candidate}
          onApply={applyAiTextReview}
          onClose={() => setAiTextReview(null)}
        />
      )}

      {/* 去AI味逐句应用后的整体撤回 */}
      {aiTextUndo !== null && (
        <div className="fixed bottom-24 right-4 z-[65] flex items-center gap-2 rounded-md border border-line bg-paper px-3 py-2 text-xs text-ink-2 shadow-lg">
          已应用去AI味改动，改动未保存
          <button className="text-accent underline underline-offset-2" onClick={undoAiTextReview}>
            撤回
          </button>
          <button className="text-ink-3 hover:text-ink" onClick={() => setAiTextUndo(null)} aria-label="关闭">
            ×
          </button>
        </div>
      )}

      {/* 选区改写后的应用内撤回（Ctrl+Z 在受控 textarea 下不可靠） */}
      {rewriteUndo && (
        <div className="fixed bottom-12 right-4 z-[65] flex items-center gap-2 rounded-md border border-line bg-paper px-3 py-2 text-xs text-ink-2 shadow-lg">
          已替换选区，改动未保存
          <button className="text-accent underline underline-offset-2" onClick={undoSelectionRewrite}>
            撤回
          </button>
          <button className="text-ink-3 hover:text-ink" onClick={() => setRewriteUndo(null)} aria-label="关闭">
            ×
          </button>
        </div>
      )}

      {/* AI 审稿：三类只读，点条目定位正文；不改正文 */}
      {aiReviewOpen && (
        <ReviewPanel
          items={aiReviewItems}
          activeIdx={aiReviewActive}
          cats={aiReviewCats}
          onToggleCat={toggleReviewCat}
          onShowAll={() => {
            setAiReviewCats(new Set());
            setAiReviewActive(null);
          }}
          onSelect={selectReviewItem}
          onRun={() => void runReview()}
          onClose={() => setAiReviewOpen(false)}
          running={aiReviewRunning}
          error={aiReviewError}
          warning={aiReviewWarning}
          latency={aiReviewLatency}
          model={aiReviewModel}
          chars={text.replace(/\s/g, "").length}
        />
      )}

      {/* 章头 Aa 排版面板 */}
      {typoOpen && <TypographyPanel onClose={() => setTypoOpen(false)} />}

      {/* 阶段AU · 责编终审：采纳草稿前的 4 条人眼勾选 + 自动旁注提示（不阻断，留痕） */}
      {adoptTarget && (
        <AdoptReviewDialog
          bookId={bookId}
          name={adoptTarget.name}
          chapter={adoptTarget.chapter}
          onClose={() => setAdoptTarget(null)}
          onConfirm={(checks, confirmedFacts) =>
            adoptDraft(adoptTarget.name, {
              human_ok: true,
              final_review: checks,
              ...(confirmedFacts !== undefined ? { confirmed_facts: confirmedFacts } : {}),
            })
          }
        />
      )}

      {/* 章头「文风检查 / AI 检测」面板（同一浮窗两个页签；AI 检测 = 阶段B 去AI味闭环） */}
      {styleOpen && activeCh != null && (
        <StyleCheckPanel
          bookId={bookId}
          chapter={activeCh}
          liveText={text}
          initialTab={styleOpen}
          focusIssueIdx={debugFocus}
          onClose={() => {
            setStyleOpen(false);
            setDebugFocus(null);
          }}
          onApplyText={(next) => {
            // 只有人点「采用」才进编辑区；不写盘，仍需人点保存（可撤回）
            setAiTextUndo(text);
            setText(next);
            setDirty(true);
            setMsg("已应用AI检测改写，改动未保存");
          }}
        />
      )}

      {/* AI 检测历史（章节菜单 + 章头都能开） */}
      {gateHistoryOpen && activeCh != null && (
        <GateHistoryPanel bookId={bookId} chapter={activeCh} onClose={() => setGateHistoryOpen(false)} />
      )}

      {/* 章节回收站（P2-13：删章后在这里一键恢复） */}
      {trashOpen && (
        <ChapterTrashDialog
          bookId={bookId}
          onClose={() => setTrashOpen(false)}
          onRestored={(n) => {
            void reloadChapters().then(() => void openChapter(n));
          }}
        />
      )}

      {/* 侧栏「存储说明」浮层：正文、备份、回滚三条，顶栏 msg 装不下 */}
      {storageTip && (
        <>
          <div className="fixed inset-0 z-[68]" onClick={() => setStorageTip(null)} />
          <div
            className="menu-pop fixed z-[70] w-[300px] max-w-[calc(100vw-24px)] px-3 py-2.5 text-xs leading-relaxed text-ink-2"
            style={{ left: Math.max(12, Math.min(storageTip.x, window.innerWidth - 312)), top: storageTip.y }}
            role="dialog"
            aria-label="存储说明"
          >
            <EscToClose onClose={() => setStorageTip(null)} selfSelector=".menu-pop" />
            <p className="ph-emboss pb-1.5">存储说明</p>
            <p className="pb-1.5">
              正文存 <span className="mono-num text-ink">chapters/第NN章.md</span>，文件即真源；索引只记章号与状态。
            </p>
            <p className="pb-1.5">保存时自动留一份 .bak 版本，章节菜单 →「版本历史 / 恢复」可回滚。</p>
            <p>顶栏备份按钮可整书打包 / 恢复；删除的章节进「章节回收站」，可一键恢复。</p>
          </div>
        </>
      )}

      {/* 顶栏「模式」下拉（旧稿实测 6 项）。
          能真做的接真（全景沉浸/极简打字/收起底栏/编辑提醒/写作分析），
          只有「提醒微动效」保留 disabled：动效依赖标注层，单独做只是无意义的闪烁。 */}
      {modeMenu && (
        <>
          <div className="fixed inset-0 z-[68]" onClick={() => setModeMenu(null)} />
          <div
            className="menu-pop fixed z-[70] w-[clamp(224px,16vw,268px)] py-1.5"
            style={{ left: Math.min(modeMenu.x, window.innerWidth - 280), top: modeMenu.y }}
            role="menu"
            aria-label="模式"
          >
            <EscToClose onClose={() => setModeMenu(null)} selfSelector=".menu-pop" />
            <p className="ph-emboss px-2.5 pb-1 pt-1">写作模式</p>
            {(
              [
                ["全景沉浸", "只留正文，Esc 退出", "immersive", false],
                ["极简打字", "收起左右栏，专心写", "focus", false],
                ["收起整个底栏", "底栏让给正文", "hide-bottom", false],
                ["编辑提醒 / 显示提醒与标注", "正文上方挂提醒条：超长段/重复词/AI味词", "notes", false],
                ["提醒微动效", "依赖正文标注层，当前只提供提醒条", null, true],
                ["写作分析", "打开节奏/排版/合规分析面板", "analysis", false],
              ] as [string, string, string | null, boolean][]
            ).map(([label, tip, act, disabled]) => (
              <button
                key={label}
                role="menuitem"
                disabled={disabled}
                title={disabled ? tip : undefined}
                onClick={() => {
                  if (disabled || !act) return;
                  if (act === "immersive") {
                    setImmersive(true);
                  } else if (act === "focus") {
                    setMode(mode === "focus" ? "write" : "focus");
                  } else if (act === "hide-bottom") {
                    setBottomHidden((v) => !v);
                  } else if (act === "notes") {
                    setNotesOpen((v) => !v);
                  } else if (act === "analysis") {
                    setGenPanelOpen(false);
                    setPolishTab("rhythm");
                  }
                  setModeMenu(null);
                }}
                className="menu-item"
              >
                <span className="flex-1">{label}</span>
                {disabled ? (
                  <span className="shrink-0 text-[10px] text-ink-3">未接入</span>
                ) : act === "immersive" && immersive ? (
                  <span className="text-accent">✓</span>
                ) : act === "focus" && mode === "focus" ? (
                  <span className="text-accent">✓</span>
                ) : act === "hide-bottom" && bottomHidden ? (
                  <span className="text-accent">✓</span>
                ) : act === "notes" && notesOpen ? (
                  <span className="text-accent">✓</span>
                ) : null}
              </button>
            ))}
          </div>
        </>
      )}

      {/* 操作菜单（规格：旧稿目录侧栏规格） */}
      <ContextMenu
        open={menu !== null}
        x={menu?.x ?? 0}
        y={menu?.y ?? 0}
        items={
          menu?.kind === "vol"
            ? volMenuItems
            : menu?.kind === "newasset"
              ? newAssetMenuItems
              : chapterMenuItems
        }
        onClose={() => setMenu(null)}
      />
    </div>
  );
}

