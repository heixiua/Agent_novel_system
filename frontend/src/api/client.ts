/** API 客户端：统一 fetch 封装 + token 管理 + 错误规范化 */

const TOKEN_KEY = "novel.token";

export class ApiError extends Error {
  status: number;
  /** 出错的方法与路径，便于定位（405 只说 Method Not Allowed 时看不出是谁） */
  method?: string;
  path?: string;
  constructor(status: number, message: string, extra?: { method?: string; path?: string }) {
    super(message);
    this.status = status;
    this.name = "ApiError";
    this.method = extra?.method;
    this.path = extra?.path;
  }
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* 忽略 */
  }
}

type RequestOptions = {
  method?: string;
  body?: unknown;
  /** 认证请求失败时回调（如 401 跳登录） */
  onUnauthorized?: () => void;
};

/** 上传（multipart）：不能走 request()，它固定 JSON.stringify。 */
async function upload<T>(path: string, form: FormData, method = "POST"): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const res = await fetch(`/api${path}`, { method, headers, body: form });
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d) => (d as { msg?: string })?.msg ?? JSON.stringify(d)).join("；")
          : (data as { message?: string })?.message || `请求失败（${res.status}）`;
    throw new ApiError(res.status, msg, { method, path: `/api${path}` });
  }
  return data as T;
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, onUnauthorized } = opts;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: text };
    }
  }

  if (!res.ok) {
    if (res.status === 401) {
      setToken(null);
      onUnauthorized?.();
    }
    let msg = `请求失败（${res.status}）`;
    if (data && typeof data === "object") {
      const obj = data as Record<string, unknown>;
      const detail = obj.detail ?? obj.error;
      if (typeof detail === "string" && detail.trim()) msg = detail;
      // 审查 P2（#10）：FastAPI 422 的 detail 是数组，原来被丢弃，界面只剩「请求失败（422）」。
      // 这里把字段名 + 具体原因拼出来，用户才知道是哪一格超限。
      else if (Array.isArray(detail)) {
        const parts = detail
          .map((d) => {
            const it = d as { loc?: (string | number)[]; msg?: string; type?: string };
            const field = (it.loc || []).filter((x) => x !== "body").join(".");
            let why = it.msg || "";
            if (it.type === "string_too_long") {
              const m = /at most (\d+) characters/.exec(why);
              why = m ? `超长（上限 ${m[1]} 字）` : "超长";
            } else if (it.type === "string_too_short") {
              why = "太短";
            } else if (it.type === "missing") {
              why = "必填";
            }
            return field ? `${field}：${why}` : why;
          })
          .filter(Boolean);
        if (parts.length) msg = `参数不合法 → ${parts.join("；")}`;
      }
    }
    // 服务端只说「Method Not Allowed」时补上方法与路径，否则没人知道是哪个请求
    if (res.status === 405 || /method not allowed/i.test(msg)) {
      msg = `${msg}（${method} /api${path}）`;
    }
    throw new ApiError(res.status, msg, { method, path: `/api${path}` });
  }
  return data as T;
}

export const api = {
  // 健康
  health: () => request<{ ok: boolean; env: string; version: string; data_dir?: string; data_dir_source?: string; test_mode?: boolean }>("/health"),
  openDataDir: () => request<{ ok: boolean }>("/system/open-data-dir", { method: "POST" }),

  // 鉴权
  login: (username: string, password: string) =>
    request<{ ok: boolean; access_token: string; user: unknown }>("/auth/login", {
      method: "POST",
      body: { username, password },
    }),
  register: (username: string, password: string, display_name = "") =>
    request<{ ok: boolean; access_token: string; user: unknown }>("/auth/register", {
      method: "POST",
      body: { username, password, display_name },
    }),
  me: (onUnauthorized?: () => void) => request<{ ok: boolean; user: unknown }>("/auth/me", { onUnauthorized }),
  authMode: () => request<{ ok: boolean; no_login: boolean }>("/auth/mode"),

  // 书
  listBooks: (onUnauthorized?: () => void) =>
    request<{ ok: boolean; books: import("./types").Book[] }>("/books", { onUnauthorized }),
  createBook: (name: string, genre = "", style = "", targetWords = 0) =>
    request<{ ok: boolean; book: import("./types").Book }>("/books", {
      method: "POST",
      body: { name, genre, style, target_words: targetWords },
    }),
  /** 一键开书：建书 + 生成开书材料 + 写第 1 章（异步任务）；intro 为可选简介补充 */
  oneClickBook: (name: string, genre = "", style = "", premise = "", targetWords = 0, intro = "") =>
    request<{
      ok: boolean;
      book: import("./types").Book;
      task_id: string;
      poll: string;
      note: string;
    }>("/books/one-click", {
      method: "POST",
      body: { name, genre, style, premise, intro, target_words: targetWords },
    }),
  /** 阶段J：建书辅助——生成书名候选（只返回候选，不写书稿/表单） */
  assistTitle: (brief: string, genre = "", benchmark = "") =>
    request<{
      ok: boolean;
      kind: "title";
      candidates: string[];
      text: string;
      model: string;
      note: string;
    }>("/books/assist/title", {
      method: "POST",
      body: { brief, genre, benchmark },
    }),
  /** 阶段J：建书辅助——生成简介候选（只返回候选，不写书稿/表单） */
  assistIntro: (brief: string, genre = "") =>
    request<{
      ok: boolean;
      kind: "intro";
      candidates: string[];
      text: string;
      model: string;
      note: string;
    }>("/books/assist/intro", {
      method: "POST",
      body: { brief, genre },
    }),
  /** 阶段M：命名器——本地典故库 12 个带出处候选，非角色/有偏好时 AI 扩 8~12 个（只返回候选） */
  assistNames: (params: { kind?: string; genre?: string; preference?: string; gender?: string }) =>
    request<import("./types").NameAssistResult>("/books/assist/names", {
      method: "POST",
      body: {
        kind: params.kind || "角色",
        genre: params.genre || "",
        preference: params.preference || "",
        gender: params.gender || "",
      },
    }),
  getBook: (id: string) => request<{ ok: boolean; book: import("./types").Book }>(`/books/${id}`),
  patchBook: (id: string, patch: Partial<Pick<import("./types").Book, "name" | "genre" | "style" | "target_words" | "phase" | "flow">>) =>
    request<{ ok: boolean; book: import("./types").Book }>(`/books/${id}`, { method: "PATCH", body: patch }),
  deleteBook: (id: string) =>
    request<{ ok: boolean; archived_to: string }>(`/books/${id}`, { method: "DELETE" }),
  listTrash: () =>
    request<{ ok: boolean; items: { slug: string; name: string; genre: string; deleted_at: string | null; bytes: number }[] }>(
      "/books/trash",
    ),
  restoreTrash: (slug: string) =>
    request<{ ok: boolean; book: import("./types").Book }>(
      `/books/trash/${encodeURIComponent(slug)}/restore`,
      { method: "POST" },
    ),
  importBook: (form: FormData) =>
    upload<{
      ok: boolean;
      dry_run: boolean;
      mode: "heading" | "length";
      note: string;
      count?: number;
      total_chars?: number;
      chapters?: { number: number; title: string; chars: number; head: string }[];
      book?: import("./types").Book;
    }>("/books/import", form),

  // 章节
  listChapters: (bookId: string) =>
    request<{ ok: boolean; chapters: import("./types").Chapter[] }>(`/books/${bookId}/chapters`),
  readChapter: (bookId: string, n: number) =>
    request<{ ok: boolean; chapter: import("./types").Chapter; text: string }>(`/books/${bookId}/chapters/${n}`),
  createChapter: (bookId: string, number: number, title: string, text: string) =>
    request<{ ok: boolean; chapter: import("./types").Chapter }>(`/books/${bookId}/chapters`, {
      method: "POST",
      body: { number, title, text },
    }),
  insertChapter: (bookId: string, anchor: number, where: "above" | "below") =>
    request<{ ok: boolean; inserted: number; shifted: number; note: string }>(
      `/books/${bookId}/chapters/insert`,
      { method: "POST", body: { anchor, where } },
    ),
  updateChapter: (bookId: string, n: number, patch: { title?: string; text?: string; base_md5?: string }) =>
    request<{ ok: boolean; chapter: import("./types").Chapter }>(`/books/${bookId}/chapters/${n}`, {
      method: "PATCH",
      body: patch,
    }),
  deleteChapter: (bookId: string, n: number) =>
    request<{ ok: boolean; deleted: number; backup: string; title?: string; trash_rel?: string; note?: string }>(
      `/books/${bookId}/chapters/${n}`,
      { method: "DELETE" },
    ),
  /** 章节回收站（P2-13）：列出可恢复的删章 */
  chapterTrash: (bookId: string) =>
    request<{
      ok: boolean;
      count: number;
      items: { file: string; number: number; title: string; bytes: number; deleted_at: string; in_subdir: boolean }[];
    }>(`/books/${bookId}/chapters/trash`),
  /** 章节回收站：一键恢复（正文+标题+章号） */
  restoreChapterTrash: (bookId: string, file: string) =>
    request<{ ok: boolean; chapter: import("./types").Chapter; restored_from: string }>(
      `/books/${bookId}/chapters/trash/restore`,
      { method: "POST", body: { file } },
    ),
  exportChapter: (bookId: string, n: number) =>
    request<{ ok: boolean; filename: string; text: string; word_count: number }>(
      `/books/${bookId}/chapters/${n}/export`,
    ),
  /** 导出本章 txt 到下载目录（后端真落盘，P1-01）；返回绝对路径 */
  exportChapterToDisk: (bookId: string, n: number) =>
    request<{ ok: boolean; path: string; filename: string; words: number; bytes: number }>(
      `/books/${bookId}/chapters/${n}/export`,
      { method: "POST" },
    ),
  /** 体检：真跑机检并落 evidence（P1-02） */
  gateRun: (bookId: string, n: number, text?: string) =>
    request<import("./types").GateRunResult>(`/books/${bookId}/chapters/${n}/gate-run`, {
      method: "POST",
      body: text == null ? {} : { text },
    }),
  /** 用本章正文建文风基准（P2-01） */
  createStyleBaseline: (bookId: string, n: number, text?: string) =>
    request<{ ok: boolean; source: string; chars: number; sample: string; note: string }>(
      `/books/${bookId}/chapters/${n}/style-baseline`,
      { method: "POST", body: text == null ? {} : { text } },
    ),
  /** 在资源管理器里定位导出文件（只允许导出目录内） */
  revealPath: (path: string) =>
    request<{ ok: boolean; path: string }>("/system/reveal", { method: "POST", body: { path } }),
  aiTextTask: (bookId: string, kind: "deai" | "title" | "custom", text: string, instruction = "") =>
    request<{ ok: boolean; kind: string; text: string; model?: string; tier?: string }>(
      `/books/${bookId}/ai/text-task`,
      { method: "POST", body: { kind, text, instruction } },
    ),
  /** 选中段局部改写：只回候选，不写正文；采纳由人点 */
  rewriteSelection: (
    bookId: string,
    text: string,
    instruction = "",
    before = "",
    after = "",
  ) =>
    request<import("./types").RewriteSelectionResult>(`/books/${bookId}/ai/text-task`, {
      method: "POST",
      body: { kind: "rewrite_selection", text, instruction, before, after },
    }),
  /** AI 审稿：只读；正文传编辑器当前内容，不读磁盘 */
  reviewChapter: (bookId: string, n: number, text: string, maxItems = 8) =>
    request<import("./types").ReviewResult>(`/books/${bookId}/chapters/${n}/review`, {
      method: "POST",
      body: { text, max_items: Math.max(1, Math.min(8, maxItems)) },
    }),
  /** 文风检查：本章 vs 文风基准样本（engine style_guard 判据） */
  styleCheck: (bookId: string, n: number, text?: string) =>
    request<import("./types").StyleCheckResult>(`/books/${bookId}/chapters/${n}/style-check`, {
      method: "POST",
      body: text == null ? {} : { text },
    }),
  /** 一致性捉虫（阶段AK · C3）：四类 P2 提示，不阻断、不写盘 */
  manuscriptDebug: (bookId: string, n: number, text?: string) =>
    request<import("./types").ManuscriptDebugResult>(`/books/${bookId}/chapters/${n}/manuscript-debug`, {
      method: "POST",
      body: text == null ? {} : { text },
    }),
  /** P2 旁注（阶段AU · C3）：AK 六类 + AO 跨场账本 → 正文区间定位，只读 */
  manuscriptAnnotations: (bookId: string, n: number, text?: string) =>
    request<import("./types").ManuscriptAnnotationsResult>(`/books/${bookId}/chapters/${n}/manuscript-annotations`, {
      method: "POST",
      body: text == null ? {} : { text },
    }),
  /** 草稿的 P2 旁注（阶段AU · C3）：采纳前终审对话框用，只读 */
  draftAnnotations: (bookId: string, name: string) => {
    const base = name.replace(/^.*[\\/]/, "");
    return request<import("./types").ManuscriptAnnotationsResult>(
      `/books/${bookId}/drafts/${encodeURIComponent(base)}/annotations`,
    );
  },
  /** 硬事实卡候选（阶段AW · C3）：采纳前终审对话框用，只读 */
  draftConfirmedFactsProposal: (bookId: string, chapter: number, name: string) => {
    const base = name.replace(/^.*[\\/]/, "");
    return request<import("./types").ConfirmedFactsProposal>(
      `/books/${bookId}/chapters/${chapter}/confirmed-facts/proposal?name=${encodeURIComponent(base)}`,
    );
  },
  /** AI 检测历史：evidence/*第NN章*.json 全量（不是只取最新） */
  gateHistory: (bookId: string, n: number) =>
    request<import("./types").GateHistory>(`/books/${bookId}/chapters/${n}/gate-history`),
  /** 去AI味检测：本地确定性（零 token）→ 评分分档 + 红线段落 + 检测历史 */
  deaiDetect: (bookId: string, n: number, text?: string) =>
    request<import("./types").DeaiReport>("/deai/detect", {
      method: "POST",
      body: text == null ? { book_id: bookId, chapter: n } : { book_id: bookId, chapter: n, text },
    }),
  /** 去AI味改写 + 自动复检：复用 AI text-task 出候选，再用同一个 detect 跑 before/after（不写正文） */
  deaiRewrite: (bookId: string, n: number, text?: string) =>
    request<import("./types").DeaiRewriteResult>("/deai/rewrite", {
      method: "POST",
      body: text == null ? { book_id: bookId, chapter: n } : { book_id: bookId, chapter: n, text },
    }),
  listBackups: (bookId: string) =>
    request<{ ok: boolean; book: string; backups: { name: string; bytes: number; size_mb: number; mtime: string }[]; note: string }>(
      `/books/${bookId}/backups`,
    ),
  createBackup: (bookId: string) =>
    request<{ ok: boolean; path: string; filename: string; files: number; size_mb: number }>(
      `/books/${bookId}/backup`,
    ),
  restoreBackup: (bookId: string, name: string) =>
    request<{ ok: boolean; restored_from: string; prerestore_copy: string; reindex: Record<string, unknown>; note: string }>(
      `/books/${bookId}/restore-backup?name=${encodeURIComponent(name)}`,
      { method: "POST" },
    ),
  passwordStatus: () =>
    request<{ ok: boolean; must_change: boolean; hint: string;
      initial_password_file?: string; initial_password_file_exists?: boolean }>(
      "/auth/password-status"),
  changePassword: (oldPassword: string, newPassword: string) =>
    request<{ ok: boolean; note: string; access_token?: string }>("/auth/change-password", {
      method: "POST",
      body: { old_password: oldPassword, new_password: newPassword },
    }).then((r) => {
      // 审查 P2（#4）：改密后旧 token 失效，后端会发一张新的，立刻换掉
      if (r.access_token) setToken(r.access_token);
      return r;
    }),
  chapterVersions: (bookId: string, n: number) =>
    request<{ ok: boolean; versions: { name: string; size: number; mtime: string }[]; current: string }>(
      `/books/${bookId}/chapters/${n}/versions`,
    ),
  restoreChapter: (bookId: string, n: number, backupName: string) =>
    request<{ ok: boolean; restored_from: string; text: string }>(
      `/books/${bookId}/chapters/${n}/restore`,
      { method: "POST", body: { backup_name: backupName } },
    ),

  // 资产
  listAssets: (bookId: string, kind?: string) =>
    request<{ ok: boolean; assets: import("./types").Asset[]; counts: Record<string, number> }>(
      `/books/${bookId}/assets${kind ? `?kind=${kind}` : ""}`,
    ),
  readAsset: (bookId: string, assetId: string) =>
    request<{
      ok: boolean;
      asset: import("./types").Asset;
      text: string;
      full_text?: string;
      focus?: string;
      readonly?: boolean;
      show_full_text?: boolean;
      note?: string;
    }>(`/books/${bookId}/assets/${assetId}`),
  createAsset: (bookId: string, payload: { kind: string; name: string; summary?: string; text?: string; aliases?: string[]; tags?: string[]; attributes?: { k: string; v: string }[] }) =>
    request<{ ok: boolean; asset: import("./types").Asset }>(`/books/${bookId}/assets`, {
      method: "POST",
      body: payload,
    }),
  updateAsset: (
    bookId: string,
    assetId: string,
    patch: {
      name?: string;
      summary?: string;
      text?: string;
      hidden_from_ai?: boolean;
      reveal_volume?: number;
      aliases?: string[];
      tags?: string[];
      attributes?: { k: string; v: string }[];
    },
  ) =>
    request<{ ok: boolean; asset: import("./types").Asset }>(`/books/${bookId}/assets/${assetId}`, {
      method: "PATCH",
      body: patch,
    }),
  deleteAsset: (bookId: string, assetId: string) =>
    request<{ ok: boolean; trashed_to: string }>(`/books/${bookId}/assets/${assetId}`, { method: "DELETE" }),
  listRelations: (bookId: string, assetId: string) =>
    request<{ ok: boolean; relations: import("./types").AssetRelation[] }>(
      `/books/${bookId}/assets/${assetId}/relations`,
    ),
  createRelation: (
    bookId: string,
    assetId: string,
    payload: { from_id: string; to_id: string; label?: string; note?: string; symmetric?: boolean },
  ) =>
    request<{ ok: boolean }>(`/books/${bookId}/assets/${assetId}/relations`, { method: "POST", body: payload }),
  deleteRelation: (bookId: string, assetId: string, relationId: string) =>
    request<{ ok: boolean }>(`/books/${bookId}/assets/${assetId}/relations/${relationId}`, { method: "DELETE" }),

  // canon 同步
  previewCanon: (bookId: string) =>
    request<{
      ok: boolean;
      total: number;
      counts: Record<string, number>;
      sample: { kind: string; name: string; summary: string }[];
    }>(`/books/${bookId}/assets/canon-preview`),
  syncCanon: (bookId: string) =>
    request<{
      ok: boolean;
      scanned: number;
      created: number;
      updated: number;
      unchanged: number;
      counts: Record<string, number>;
    }>(`/books/${bookId}/assets/sync-canon`, { method: "POST" }),

  // 档案（装配 canon 真源）
  rebuildArchive: (bookId: string) =>
    request<{
      ok: boolean;
      generated_at: string;
      chapters: number;
      characters: number;
      foreshadows: number;
      files: string[];
      counts: Record<string, number>;
    }>(`/books/${bookId}/archive/rebuild`, { method: "POST" }),
  getChapterArchive: (bookId: string, n: number) =>
    request<{
      ok: boolean;
      chapter: number;
      title: string;
      subject: string;
      sections: { tag: string; text: string; source: string }[];
      counts: Record<string, number>;
      sources: string[];
      empty: boolean;
    }>(`/books/${bookId}/archive/chapter/${n}`),
  getCharacterArchive: (bookId: string, name: string, uptoChapter?: number) =>
    request<{
      ok: boolean;
      title: string;
      subject: string;
      sections: { tag: string; text: string; source: string }[];
      sources: string[];
      empty: boolean;
    }>(
      `/books/${bookId}/archive/character/${encodeURIComponent(name)}${
        uptoChapter != null ? `?upto_chapter=${uptoChapter}` : ""
      }`,
    ),

  // 用户设置（不同 agent 用不同模型）
  getModelCatalog: () =>
    request<{
      ok: boolean;
      roles: Record<string, string>;
      models: { provider: string; model: string; label: string }[];
      groups: { id: string; label: string; models: { provider: string; model: string; label: string }[] }[];
      fallback_chain: string[];
      fallback_chain_labels?: string[];
      role_temperature: Record<string, number>;
    }>("/settings/models"),
  getSettings: () => request<{ ok: boolean; values: Record<string, string> }>("/settings"),
  getModelReadiness: () =>
    request<{
      ok: boolean;
      ready: boolean;
      source: "user_model" | "default_chain";
      model: string;
      channels: { name: string; model: string; ready: boolean; why: string }[];
      hint: string;
    }>("/settings/model-readiness"),
  listCustomModels: () =>
    request<{
      ok: boolean;
      items: {
        provider: string; model: string; label: string; base_url: string; kind: string; has_key: boolean;
        verified?: boolean; verify_note?: string; verify_status?: string; verified_at?: string;
      }[];
    }>("/settings/custom-models"),
  addCustomModel: (body: {
    provider: string; model: string; label?: string; base_url?: string; api_key?: string; kind?: string;
  }) => request<{
    ok: boolean; count: number; verified?: boolean; verify_note?: string; verify_status?: string;
  }>("/settings/custom-models", { method: "POST", body }),
  deleteCustomModel: (provider: string, model: string) =>
    request<{ ok: boolean; count: number }>(
      `/settings/custom-models?provider=${encodeURIComponent(provider)}&model=${encodeURIComponent(model)}`,
      { method: "DELETE" },
    ),
  patchSettings: (values: Record<string, string>) =>
    request<{ ok: boolean; saved: Record<string, string> }>("/settings", { method: "PATCH", body: { values } }),

  // 网页 AI 网关状态（webai2api，保留：/web-ai/gateway 查的是网关而非豆包 DOM 通道）
  // 生成正文：默认走角色 agent + 叙述者合成（MiroFish 路线）；sceneSim=false 才用单写手
  generateChapterAsync: (bookId: string, n: number, instruction = "", check = true, force = true, sceneSim = true) =>
    request<{ ok: boolean; task_id: string; poll: string; note: string }>(
      `/books/${bookId}/chapters/${n}/generate-async`,
      { method: "POST", body: { instruction, check, model: "", force, scene_sim: sceneSim } },
    ),
  generateNextChapterAsync: (bookId: string, instruction = "", repairRounds = 2, force = true, sceneSim = true) =>
    request<{ ok: boolean; task_id: string; chapter: number; poll: string; note: string }>(
      `/books/${bookId}/next-chapter/generate-async`,
      { method: "POST", body: { instruction, check: true, model: "", force, repair_rounds: repairRounds, scene_sim: sceneSim } },
    ),
  cancelTask: (taskId: string) =>
    request<{ ok: boolean; task: { status: string }; idem_released: boolean; note: string }>(
      `/tasks/${taskId}/cancel`,
      { method: "POST" },
    ),
  retryTask: (taskId: string) =>
    request<{ ok: boolean; task?: { status: string }; note?: string }>(`/tasks/${taskId}/retry`, {
      method: "POST",
    }),
  // 阶段E：流程停点——暂停在 check 的任务点「继续」，从 check 接着跑（新任务入队）
  continueTask: (taskId: string) =>
    request<{
      ok: boolean;
      task?: { id: string; status: string };
      continued_from?: string;
      paused_at?: string;
      queued?: boolean;
      queue_error?: string | null;
      note?: string;
    }>(`/tasks/${taskId}/continue`, { method: "POST" }),
  exportBook: (bookId: string, fmt: "md" | "txt" = "md") =>
    request<{ ok: boolean; filename: string; text: string; chapters: number; words: number; missing_files: number[]; note: string }>(
      `/books/${bookId}/export?fmt=${fmt}`,
    ),
  /** 整书导出到下载目录（后端真落盘，P1-01） */
  exportBookToDisk: (bookId: string, fmt: "md" | "txt" = "md") =>
    request<{ ok: boolean; path: string; filename: string; chapters: number; words: number; missing_files: number[]; note: string }>(
      `/books/${bookId}/export?fmt=${fmt}`,
      { method: "POST" },
    ),
  reindexBook: (bookId: string) =>
    request<{ ok: boolean; added: unknown[]; fixed_md5: unknown[]; fixed_path: unknown[]; missing: number[]; note: string }>(
      `/books/${bookId}/reindex`,
      { method: "POST" },
    ),
  // 用量（服务端账本；客户端不计数）
  usageSummary: (days = 30) =>
    request<{
      ok: boolean;
      days: number;
      scope: string;
      total: { calls: number; ok: number; prompt_tokens: number; completion_tokens: number; total_tokens: number; degraded: number };
      by_model: Record<string, { calls: number; prompt_tokens: number; completion_tokens: number }>;
      by_day: Record<string, { calls: number; prompt_tokens: number; completion_tokens: number }>;
      by_role: Record<string, { calls: number; prompt_tokens: number; completion_tokens: number }>;
    }>(`/usage/summary?days=${days}`),
  usageQuota: () =>
    request<{
      ok: boolean;
      enabled: boolean;
      scope: "user" | "global" | "none";
      used_tokens: number;
      limit_tokens: number;
      remaining: number;
      exceeded: boolean;
    }>("/usage/quota"),
  usageUsers: () =>
    request<{
      ok: boolean;
      days: number;
      users: { id: string; username: string; display_name: string; is_admin: boolean; used_tokens: number; quota_tokens: number }[];
    }>("/usage/users"),
  setUserQuota: (uid: string, tokens: number) =>
    request<{ ok: boolean; user_id: string; quota_tokens: number }>(`/usage/users/${uid}/quota`, {
      method: "POST",
      body: { tokens },
    }),
  // AI 通道（我方自己的接口，包装 vendored 后端能力；UI 我方实现）
  // 注：原 webAiGateway(/web-ai/gateway) 已随豆包 DOM 通道删除，后端无此路由
  aiChannels: () =>
    request<{
      ok: boolean;
      enabled: boolean;
      hint?: string;
      api_base?: string;
      health?: {
        status?: string;
        version?: string;
        accounts_available?: number;
        accounts_logged_in?: number;
        accounts_unverified?: number;
        accounts_total?: number;
        keys_total?: number;
      };
      channels: {
        id: string;
        label: string;
        need_login: boolean;
        note: string;
        accounts: number;
        account_ids?: string[];
        ready: number;
        logged_in?: number;
        unverified?: number;
        state?: "未登录" | "已登录未验证" | "已验证可用";
        why?: string;
      }[];
    }>("/ai-channels-mine"),
  aiChannelConnect: (provider: string, label: string) =>
    request<{
      ok: boolean;
      account_id?: string;
      account?: { id?: string; provider?: string; name?: string };
      reused?: boolean;
      error?: string;
    }>(
      "/ai-channels-mine/accounts",
      { method: "POST", body: { provider, name: label } },
    ),
  // channel="doubao"：走本机豆包 CLI 扫码登录（返回 qr_path + qr_data_url）
  aiChannelLogin: (accountId: string, channel?: string) =>
    request<{
      ok: boolean;
      state?: string;
      error?: string;
      qr_path?: string;
      qr_data_url?: string;
      detail?: string;
      already_logged_in?: boolean;
    }>(
      "/ai-channels-mine/accounts/login",
      { method: "POST", body: channel ? { account_id: accountId, channel } : { account_id: accountId } },
    ),
  aiChannelLoginState: (accountId: string) =>
    request<{ ok: boolean; state: string; logged_in?: boolean; detail?: string }>(
      `/ai-channels-mine/accounts/login-state?account_id=${encodeURIComponent(accountId)}`,
    ),
  aiChannelCheckAll: () =>
    request<{ ok: boolean; results?: { id: string; status: string }[]; error?: string }>(
      "/ai-channels-mine/accounts/check-all",
      { method: "POST", body: {} },
    ),
  aiChannelSetKey: (provider: string, key: string, label: string) =>
    request<{ ok: boolean; account_id?: string; error?: string }>(
      "/ai-channels-mine/set-key",
      { method: "POST", body: { provider, key, name: label } },
    ),

  // 全书档案（目录工具行：现状/随章变化/数值 3 tab）
  getWholeArchive: (bookId: string) =>
    request<{
      ok: boolean;
      tabs: Record<string, { subject: string; tag: string; text: string; source: string }[]>;
      counts: Record<string, number>;
      subjects: number;
      sources: string[];
      empty: boolean;
    }>(`/books/${bookId}/archive/whole`),

  // 关系自动识别（LLM 抽取 + 机器校验）
  extractRelations: (
    bookId: string,
    opts: { chapterLimit?: number; maxChars?: number; accept?: Record<string, unknown>[] },
  ) =>
    request<{
      ok: boolean;
      dry_run?: boolean;
      mode?: string;
      model?: string;
      chapters_scanned?: number[];
      raw_count?: number;
      valid_count?: number;
      rejected_count?: number;
      rejected?: string[];
      relations?: {
        from: string;
        to: string;
        label: string;
        symmetric: boolean;
        evidence: string;
        chapter: number;
      }[];
      created?: number;
      skipped?: number;
    }>(`/books/${bookId}/relations/extract`, {
      method: "POST",
      body: {
        chapter_limit: opts.chapterLimit ?? 6,
        max_chars: opts.maxChars ?? 6000,
        ...(opts.accept ? { accept: opts.accept } : {}),
      },
    }),

  // 本章设定候选（7 类；默认 dry-run，accept 才入库）
  extractAssets: (
    bookId: string,
    opts: { chapter?: number; maxChars?: number; accept?: Record<string, unknown>[] },
  ) =>
    request<{
      ok: boolean;
      dry_run?: boolean;
      mode?: string;
      chapter?: number;
      model?: string;
      degraded?: boolean;
      raw_count?: number;
      valid_count?: number;
      rejected_count?: number;
      rejected?: string[];
      candidates?: {
        kind: string;
        kind_label: string;
        name: string;
        summary: string;
        evidence: string;
        confidence: string;
        chapter: number;
      }[];
      created?: number;
      skipped?: number;
      created_items?: { kind: string; name: string; rel_path: string }[];
    }>(`/books/${bookId}/assets/extract`, {
      method: "POST",
      body: {
        ...(opts.chapter ? { chapter: opts.chapter } : {}),
        max_chars: opts.maxChars ?? 12000,
        ...(opts.accept ? { accept: opts.accept } : {}),
      },
    }),

  // 任务
  listTasks: () => request<{ ok: boolean; tasks: import("./types").Task[] }>("/tasks"),
  getTask: (id: string) =>
    request<{ ok: boolean; task: import("./types").Task; events: { at: string; level: string; message: string }[] }>(
      `/tasks/${id}`,
    ),

  // 大纲
  listOutlines: (bookId: string, kind?: string) =>
    request<{ ok: boolean; items: import("./types").OutlineItem[]; counts: import("./types").OutlineCounts }>(
      `/books/${bookId}/outlines${kind ? `?kind=${kind}` : ""}`,
    ),
  readOutline: (bookId: string, relPath: string) =>
    request<import("./types").OutlineRead>(
      `/books/${bookId}/outlines/read?rel_path=${encodeURIComponent(relPath)}`,
    ),
  saveOutline: (bookId: string, relPath: string, text: string) =>
    request<{ ok: boolean; item: import("./types").OutlineItem }>(
      `/books/${bookId}/outlines?rel_path=${encodeURIComponent(relPath)}`,
      { method: "PATCH", body: { text } },
    ),
  createOutline: (bookId: string, relPath: string, text: string) =>
    request<{ ok: boolean; item: import("./types").OutlineItem }>(`/books/${bookId}/outlines`, {
      method: "POST",
      body: { rel_path: relPath, text },
    }),

  // 章纲卡字段级编辑（只替换目标段，不重建整篇）
  readCardStructured: (bookId: string, relPath: string) =>
    request<import("./types").CardStructured>(
      `/books/${bookId}/outlines/card?rel_path=${encodeURIComponent(relPath)}`,
    ),
  patchCardFields: (bookId: string, relPath: string, fields: Record<string, string>, ensureMissing = false) =>
    request<{
      ok: boolean;
      changed: string[];
      added: string[];
      old_chars: number;
      new_chars: number;
      md5: string;
    }>(`/books/${bookId}/outlines/card?rel_path=${encodeURIComponent(relPath)}`, {
      method: "PATCH",
      body: { fields, ensure_missing: ensureMissing },
    }),

  // 卷弧地图与细纲滚动生成
  getArcMap: (bookId: string) =>
    request<{
      ok: boolean;
      volumes: {
        volume: number;
        arcs: { code: string; name: string; start: number; end: number }[];
      }[];
      volume_count: number;
      arc_count: number;
      chapter_span: [number, number] | null;
    }>(`/books/${bookId}/outlines/arc-map`),
  locateChapter: (bookId: string, chapter: number) =>
    request<{
      ok: boolean;
      chapter: number;
      arc: { code: string; name: string; start: number; end: number; volume: number } | null;
      has_detail: boolean;
      detail_bytes: number;
      has_card: boolean;
    }>(`/books/${bookId}/outlines/locate?chapter=${chapter}`),
  rollDetail: (
    bookId: string,
    opts: { startChapter: number; count?: number; instruction?: string; dryRun?: boolean; overwrite?: boolean },
  ) =>
    request<{
      ok: boolean;
      dry_run: boolean;
      requested: number;
      saved: number;
      results: {
        chapter: number;
        ok: boolean;
        arc?: string;
        skipped?: boolean;
        reason?: string;
        saved?: string;
        chars?: number;
        problems?: string[];
        warnings?: string[];
        model?: string;
        elapsed?: number;
        error?: string;
        context?: Record<string, number>;
      }[];
    }>(`/books/${bookId}/outlines/roll`, {
      method: "POST",
      body: {
        start_chapter: opts.startChapter,
        count: opts.count ?? 1,
        instruction: opts.instruction ?? "",
        dry_run: opts.dryRun ?? false,
        overwrite: opts.overwrite ?? false,
      },
    }),

  // 生产（上下文装配 / 草稿）
  getContext: (bookId: string, n: number) =>
    request<import("./types").ContextAssembly>(`/books/${bookId}/chapters/${n}/context`),
  getContextConfig: (bookId: string) =>
    request<{ ok: boolean; book_id: string; config: import("./types").ContextConfig }>(
      `/books/${bookId}/context-config`,
    ),
  saveContextConfig: (bookId: string, config: import("./types").ContextConfig) =>
    request<{ ok: boolean; book_id: string; config: import("./types").ContextConfig }>(
      `/books/${bookId}/context-config`,
      { method: "PUT", body: { config } },
    ),
  createDraft: (bookId: string, n: number, instruction: string, model = "") =>
    request<{ ok: boolean; draft: string; context_total_bytes: number; within_budget: boolean; missing: string[]; note: string }>(
      `/books/${bookId}/chapters/${n}/draft`,
      { method: "POST", body: { instruction, model } },
    ),
  listDrafts: (bookId: string) =>
    request<{ ok: boolean; drafts: import("./types").DraftItem[] }>(`/books/${bookId}/drafts`),
  adoptDraft: (
    bookId: string,
    name: string,
    opts?: {
      human_ok?: boolean;
      final_review?: Partial<import("./types").FinalReviewChecks>;
      confirmed_facts?: import("./types").ConfirmedFact[];
    },
  ) => {
    // 审查 P1（#1）：调用方可能传 "drafts/ch01.json" 相对路径，
    // 直接 encode 后 %2F 让路由匹配不上 → 405。统一取 basename。
    const base = name.replace(/^.*[\\/]/, "");
    const body: Record<string, unknown> = {
      human_ok: !!opts?.human_ok,
      final_review: opts?.final_review ?? {},
    };
    if (opts?.confirmed_facts !== undefined) body.confirmed_facts = opts.confirmed_facts;
    return request<{
      ok: boolean;
      adopted_to: string;
      word_count: number;
      chapter?: number;
      status?: string;
      check_pass?: boolean;
      adoption_review?: import("./types").AdoptionReviewRecord;
      confirmed_facts?: { ok?: boolean; skipped?: boolean; count?: number; path?: string };
    }>(
      `/books/${bookId}/drafts/${encodeURIComponent(base)}/adopt`,
      {
        method: "POST",
        body,
      },
    );
  },

  // 真实生成（LLM）
  generateChapter: (bookId: string, n: number, instruction: string, check = true) =>
    request<{
      ok: boolean;
      task_id: string;
      draft?: string;
      words?: number;
      model?: string;
      degraded?: boolean;
      check?: {
        pass: boolean;
        p1_count: number;
        p2_count: number;
        summary: string;
        issues: { level: string; type: string; quote: string; why: string; fix: string }[];
      } | null;
      gates?: {
        ok: boolean;
        all_available: boolean;
        problems: string[];
        results: Record<string, unknown>;
      } | null;
      note?: string;
      error?: string;
    }>(`/books/${bookId}/chapters/${n}/generate`, {
      method: "POST",
      body: { instruction, check },
    }),
  readDraft: (bookId: string, name: string) =>
    request<{ ok: boolean; draft: Record<string, unknown> }>(
      `/books/${bookId}/drafts/${encodeURIComponent(name)}`,
    ),

  // 章纲卡片板（权威规格第六节）
  getOutlineBoard: (bookId: string) =>
    request<import("./types").OutlineBoard>(`/books/${bookId}/outlines/board`),

  // 章节 AI 检测完成度
  getChapterGateStatus: (bookId: string, n: number) =>
    request<import("./types").ChapterGateStatus>(`/books/${bookId}/chapters/${n}/gate-status`),

  // 统一 AI 会话（读全书 + 写逐条确认 + 可撤销）
  listChatSessions: (bookId: string) =>
    request<{ ok: boolean; sessions: import("./types").ChatSession[] }>(`/books/${bookId}/chat/sessions`),
  createChatSession: (bookId: string, payload: { title?: string; model?: string; persona?: string; materials?: Record<string, unknown> }) =>
    request<{ ok: boolean; session_id: string; title: string }>(`/books/${bookId}/chat/sessions`, {
      method: "POST", body: payload,
    }),
  getChatSession: (bookId: string, sid: string) =>
    request<{
      ok: boolean;
      session: import("./types").ChatSession;
      messages: import("./types").ChatMessage[];
      reverts: import("./types").ChatRevert[];
    }>(`/books/${bookId}/chat/sessions/${sid}`),
  getChatMaterials: (bookId: string, sid: string) =>
    request<{
      ok: boolean;
      chapter: number | null;
      items: import("./types").ChatMaterial[];
      budget: number;
      used_chars: number;
      included_count: number;
      missing: string[];
    }>(`/books/${bookId}/chat/sessions/${sid}/materials`),
  patchChatSession: (bookId: string, sid: string, patch: { title?: string; materials?: Record<string, unknown> }) =>
    request<{ ok: boolean; title: string; materials: Record<string, unknown> }>(`/books/${bookId}/chat/sessions/${sid}`, {
      method: "PATCH", body: patch,
    }),
  postChatMessage: (bookId: string, sid: string, content: string, opts?: { agent?: string; persona_id?: string }) =>
    request<{
      ok: boolean;
      user_message?: import("./types").ChatMessage;
      message: import("./types").ChatMessage;
      rejected_proposals: string[];
      model?: string;
      note?: string;
      agent?: string;
      persona?: { id: string; title: string; official: boolean } | null;
      injection_log?: import("./types").PersonaInjectionLog;
      materials_used?: {
        items: import("./types").ChatMaterial[];
        budget: number;
        used_chars: number;
        included_count: number;
        missing: string[];
      };
    }>(`/books/${bookId}/chat/sessions/${sid}/messages`, {
      method: "POST",
      body: {
        content,
        agent: opts?.agent || "assistant",
        persona_id: opts?.persona_id || "",
      },
    }),
  // 阶段E：自定义 Persona（官方模板 + 自定义；官方不可改删，可复制）
  listChatPersonas: (bookId: string) =>
    request<{ ok: boolean; personas: import("./types").Persona[]; agents: Record<string, string> }>(
      `/books/${bookId}/chat/personas`,
    ),
  createChatPersona: (
    bookId: string,
    payload: { title: string; prompt: string; agents: string[]; doc_ids: string[] },
  ) =>
    request<{ ok: boolean; persona: import("./types").Persona }>(`/books/${bookId}/chat/personas`, {
      method: "POST",
      body: payload,
    }),
  updateChatPersona: (
    bookId: string,
    pid: string,
    payload: { title?: string; prompt?: string; agents?: string[]; doc_ids?: string[] },
  ) =>
    request<{ ok: boolean; persona: import("./types").Persona }>(
      `/books/${bookId}/chat/personas/${pid}`,
      { method: "PATCH", body: payload },
    ),
  deleteChatPersona: (bookId: string, pid: string) =>
    request<{ ok: boolean; persona_id: string }>(`/books/${bookId}/chat/personas/${pid}`, {
      method: "DELETE",
    }),
  duplicateChatPersona: (bookId: string, pid: string) =>
    request<{ ok: boolean; persona: import("./types").Persona }>(
      `/books/${bookId}/chat/personas/${pid}/duplicate`,
      { method: "POST" },
    ),
  confirmChatProposal: (bookId: string, mid: string) =>
    request<{ ok: boolean; written_to: string; backup: string; revert_id: string; remaining_proposals: number }>(
      `/books/${bookId}/chat/messages/${mid}/confirm`, { method: "POST" },
    ),
  undoChatRevert: (bookId: string, rid: string) =>
    request<{ ok: boolean; restored: string }>(`/books/${bookId}/chat/reverts/${rid}/undo`, { method: "POST" }),
  chatDeleteSession: (bookId: string, sid: string) =>
    request<{ ok: boolean; session_id: string }>(
      `/books/${bookId}/chat/sessions/${sid}`,
      { method: "DELETE" },
    ),

  // 光标级定向续写（多候选，人工确认插入）
  continueAtCursor: (
    bookId: string,
    n: number,
    opts: { intent: string; cursor: number; before: string; after: string; count?: number; instruction?: string },
  ) =>
    request<import("./types").ContinueResult>(`/books/${bookId}/chapters/${n}/continue`, {
      method: "POST",
      body: {
        intent: opts.intent,
        cursor: opts.cursor,
        before: opts.before,
        after: opts.after,
        count: opts.count ?? 3,
        instruction: opts.instruction ?? "",
      },
    }),
};
