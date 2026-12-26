import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { appConfirm, appPrompt } from "@/features/ui/appDialogs";
import { IconClose, IconGear } from "@/components/icons";
import { EscToClose } from "@/components/ui/EscToClose";

/**
 * 设置面板（参考旧稿/Nove：不同身份 agent 用不同模型）
 *
 * 模型候选来自后端 /settings/models（读 engine/config/providers.json 真源）；
 * 用户选择存 DB /settings，key=model.<role>。
 */
type Catalog = {
  roles: Record<string, string>;
  models: { provider: string; model: string; label: string }[];
  groups?: { id: string; label: string; models: { provider: string; model: string; label: string }[] }[];
  fallback_chain: string[];
  fallback_chain_labels?: string[];
  role_temperature: Record<string, number>;
};

type Readiness = {
  ready: boolean;
  source: string;
  model: string;
  channels: { name: string; model: string; ready: boolean; why: string; state?: string; key_env?: string }[];
  hint: string;
  agnes_key_present?: boolean;
  agnes_key_name?: string;
};

type CustomModel = {
  provider: string; model: string; label: string; base_url: string; kind: string; has_key: boolean;
  verified?: boolean; verify_note?: string; verify_status?: string; verified_at?: string;
};

/** 常见供应商预设：一点就填 BaseURL + 模型，用户只补 Key（P1-04 清洁机 0→1）。 */
const PRESETS: { id: string; label: string; provider: string; model: string; base_url: string; hint: string }[] = [
  { id: "openai", label: "OpenAI 兼容", provider: "openai", model: "gpt-4o-mini", base_url: "https://api.openai.com/v1", hint: "任何兼容 /v1/chat/completions 的网关都行" },
  { id: "deepseek", label: "DeepSeek", provider: "deepseek", model: "deepseek-chat", base_url: "https://api.deepseek.com/v1", hint: "国内直连，价格低" },
  { id: "volcengine", label: "火山方舟", provider: "volcengine", model: "deepseek-v4-1-flash-261017", base_url: "https://ark.cn-beijing.volces.com/api/v3", hint: "国内直连；DeepSeek 快且中文稳，需方舟 Key" },
  { id: "nvidia", label: "NVIDIA NIM", provider: "nvidia", model: "nvidia/nemotron-3.5-lightning-30b-a3b", base_url: "https://integrate.api.nvidia.com/v1", hint: "OpenAI 兼容；需自备 NVIDIA API Key" },
  { id: "ollama", label: "本地 Ollama", provider: "ollama", model: "qwen3:8b", base_url: "http://127.0.0.1:11434/v1", hint: "本机跑，不要 Key，先 ollama serve" },
];

export function SettingsPanel({ onClose }: { onClose: () => void }) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [customModels, setCustomModels] = useState<CustomModel[]>([]);
  const [addingModel, setAddingModel] = useState(false);
  const [newModel, setNewModel] = useState({ provider: "", model: "", label: "", base_url: "", api_key: "" });
  const [verifyNote, setVerifyNote] = useState("");
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [webBusy, setWebBusy] = useState("");  // AI 通道按钮的忙碌态
  // 豆包 CLI 扫码登录（channel="doubao"）
  const [doubaoLoggedIn, setDoubaoLoggedIn] = useState<boolean | null>(null);
  const [doubaoDetail, setDoubaoDetail] = useState("");
  const [doubaoQr, setDoubaoQr] = useState("");
  const [dataDir, setDataDir] = useState("");
  const [dataDirSource, setDataDirSource] = useState("");
  const [openingDir, setOpeningDir] = useState(false);
  const aiChannelRef = useRef<HTMLDivElement>(null);
  const [focusChannel, setFocusChannel] = useState(false);

  function focusAiChannel() {
    setAddingModel(false);
    setFocusChannel(true);
    requestAnimationFrame(() => {
      aiChannelRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
      const first = aiChannelRef.current?.querySelector<HTMLElement>("button");
      first?.focus({ preventScroll: true });
    });
    window.setTimeout(() => setFocusChannel(false), 2200);
  }

  // AI 通道网关（webai2api：DeepSeek/Kimi/千问/智谱）
  const [gateway, setGateway] = useState<{
    enabled: boolean;
    hint?: string;
    api_base?: string;
    health?: {
      status?: string; version?: string; accounts_available?: number;
      accounts_logged_in?: number; accounts_unverified?: number; keys_total?: number;
    };
    channels: {
      id: string; label: string; need_login: boolean; note: string; accounts: number;
      account_ids?: string[]; ready: number; logged_in?: number; unverified?: number;
      state?: "未登录" | "已登录未验证" | "已验证可用"; why?: string;
    }[];
  } | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [c, s, r, h] = await Promise.all([
          api.getModelCatalog(), api.getSettings(), api.getModelReadiness().catch(() => null),
          api.health().catch(() => null),
        ]);
        if (!alive) return;
        setCatalog(c);
        setValues(s.values ?? {});
        setReadiness(r);
        setDataDir(h?.data_dir || "");
        setDataDirSource(h?.data_dir_source || "");
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : "加载设置失败");
      }
    })();
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const g = await api.aiChannels();
        setGateway(g);
      } catch {
        setGateway({ enabled: false, channels: [], hint: "查询 AI 通道状态失败" });
      }
    })();
    void refreshDoubaoState();
    void loadCustomModels();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function refreshDoubaoState() {
    try {
      const st = await api.aiChannelLoginState("doubao");
      setDoubaoLoggedIn(!!st.logged_in);
      setDoubaoDetail(st.detail || "");
    } catch {
      setDoubaoLoggedIn(false);
      setDoubaoDetail("查询豆包登录状态失败");
    }
  }

  /** 豆包 CLI 扫码登录：起 login 拿二维码 → 轮询 login-state 直到已登录 */
  async function doubaoLogin() {
    setWebBusy("login-doubao"); setErr(""); setMsg(""); setDoubaoQr("");
    try {
      const started = await api.aiChannelLogin("doubao", "doubao");
      if (!started.ok) throw new Error(started.error || "无法启动豆包扫码登录");
      if (started.already_logged_in) {
        setDoubaoLoggedIn(true);
        setDoubaoDetail(started.detail || "已登录");
        setMsg("豆包：当前已登录");
        return;
      }
      if (!started.qr_data_url && !started.qr_path) throw new Error("未返回登录二维码");
      setDoubaoQr(started.qr_data_url || "");
      setDoubaoDetail(started.detail || "等待手机扫码确认");
      setMsg("豆包：请用手机豆包 App 扫码并在手机上确认…");
      let loggedIn = false;
      for (let i = 0; i < 150; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        const st = await api.aiChannelLoginState("doubao");
        if (st.logged_in) {
          loggedIn = true;
          setDoubaoLoggedIn(true);
          setDoubaoDetail(st.detail || "已登录");
          setDoubaoQr("");
          setMsg("豆包：登录成功");
          break;
        }
      }
      if (!loggedIn) throw new Error("豆包登录未完成（5 分钟未收到成功状态），请重新扫码");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "豆包登录失败");
    } finally { setWebBusy(""); }
  }

  async function loadCustomModels() {
    try {
      const r = await api.listCustomModels();
      setCustomModels(r.items ?? []);
    } catch { /* 忽略 */ }
  }

  async function addCustomModel() {
    if (!newModel.provider.trim() || !newModel.model.trim()) return;
    setErr(""); setMsg(""); setVerifyNote("");
    try {
      const r = await api.addCustomModel({
        provider: newModel.provider.trim(),
        model: newModel.model.trim(),
        label: newModel.label.trim(),
        base_url: newModel.base_url.trim(),
        api_key: newModel.api_key.trim(),
      });
      setNewModel({ provider: "", model: "", label: "", base_url: "", api_key: "" });
      setAddingModel(false);
      setVerifyNote(r.verify_note || "");
      setMsg(r.verified ? "已添加并验证通过" : "已添加（未验证，生成时可能失败）");
      await loadCustomModels();
      const [c, rd] = await Promise.all([api.getModelCatalog(), api.getModelReadiness().catch(() => null)]);
      setCatalog(c);
      setReadiness(rd);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "添加失败");
    }
  }

  async function removeCustomModel(provider: string, model: string) {
    if (!(await appConfirm(`删除自定义模型 ${model}？`, {
      title: "删除模型",
      confirmText: "删除",
      tone: "danger",
    }))) return;
    setErr(""); setMsg("");
    try {
      await api.deleteCustomModel(provider, model);
      setMsg("已删除");
      await loadCustomModels();
      const c = await api.getModelCatalog();
      setCatalog(c);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除失败");
    }
  }

  /** 网页 AI（豆包等 DOM 通道）：发一条测试提问，浏览器会弹出让用户登录 */
  /** AI 通道：登录（需扫码的平台） */
  async function channelLogin(ch: { id: string; label: string; accounts?: number; account_ids?: string[] }) {
    setWebBusy(`login-${ch.id}`); setErr(""); setMsg("");
    try {
      let accountId = ch.account_ids?.[0] || "";
      if (!accountId) {
        const r = await api.aiChannelConnect(ch.id, ch.label);
        // 后端历史返回过 account.id，现在统一返回 account_id；两处都兼容，
        // 不能因为字段名不一致把“添加成功”误报成“添加账号失败”。
        accountId = r.account_id || r.account?.id || "";
        if (!r.ok || !accountId) throw new Error(r.error || "添加账号失败");
      }
      setMsg(`${ch.label}：请在弹出的浏览器窗口里登录（扫码/账密/验证码）…`);
      const started = await api.aiChannelLogin(accountId);
      if (!started.ok) throw new Error(started.error || "无法启动登录窗口");
      // 轮询登录状态（最多 5 分钟）；成功必须真的收到 success，不能轮询完就报成功
      let loggedIn = false;
      for (let i = 0; i < 150; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        const st = await api.aiChannelLoginState(accountId);
        if (st.state === "success") { loggedIn = true; setMsg(`${ch.label}：登录成功`); break; }
        if (st.state === "failed" || st.state === "timeout" || st.state === "error") {
          throw new Error(st.detail || `登录失败：${st.state}`);
        }
      }
      if (!loggedIn) throw new Error("登录未完成（5 分钟未收到成功状态），请重新点登录");
      // 登录成功只代表拿到 cookie，不等于可用；立刻做一次短探活，
      // 失败就保持「已登录未验证」，并提示重登，绝不直接显示可用。
      setMsg(`${ch.label}：登录成功，正在探活…`);
      try {
        const chk = await api.aiChannelCheckAll();
        if (!chk.ok) setMsg(`${ch.label}：已登录未验证（${chk.error || "探活未通过"}）`);
      } catch (e) {
        setMsg(`${ch.label}：已登录未验证（${e instanceof Error ? e.message : "探活失败"}）`);
      }
      const g = await api.aiChannels();
      setGateway(g);
    } catch (e) {
      setMsg("");
      setErr(e instanceof Error ? e.message : "登录失败");
    } finally { setWebBusy(""); }
  }

  /** AI 通道：填 Key（免登录平台） */
  async function channelSetKey(ch: { id: string; label: string }) {
    const key = await appPrompt(`${ch.label}：请输入 API Key`, "", {
      title: `${ch.label} API Key`,
      confirmText: "保存",
      placeholder: "粘贴 API Key",
    });
    if (!key) return;
    setWebBusy(`key-${ch.id}`); setErr(""); setMsg("");
    try {
      await api.aiChannelSetKey(ch.id, key.trim(), ch.label);
      setMsg(`${ch.label}：Key 已保存`);
      const g = await api.aiChannels();
      setGateway(g);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存 Key 失败");
    } finally { setWebBusy(""); }
  }

  async function openDataDir() {
    setOpeningDir(true); setMsg(""); setErr("");
    try {
      await api.openDataDir();
      setMsg("已打开数据目录");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "打开数据目录失败");
    } finally {
      setOpeningDir(false);
    }
  }

  async function save() {
    setSaving(true); setMsg(""); setErr("");
    try {
      // 只提交设置表单自己的字段（P2-08）。GET /settings 还混着
      // password_changed / custom_models 这类系统内部键，原样 PATCH 会被后端拒绝。
      const payload: Record<string, string> = {};
      for (const [k, v] of Object.entries(values)) {
        if (k.startsWith("model.") || k.startsWith("temp.")) payload[k] = v;
      }
      const r = await api.patchSettings(payload);
      const keys = Object.keys(r.saved ?? {});
      const ignored = Object.keys((r as { ignored?: Record<string, string> }).ignored ?? {});
      setMsg(
        `已保存 ${keys.length} 项` +
          (ignored.length ? `（跳过 ${ignored.length} 个系统内部键：${ignored.join("、")}）` : ""),
      );
      // 回读一次，保证界面显示的就是落库的值，不靠本地 state 猜
      const [s, rd] = await Promise.all([api.getSettings(), api.getModelReadiness().catch(() => null)]);
      setValues(s.values ?? {});
      setReadiness(rd);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally { setSaving(false); }
  }

  return (
    <>
    <div className="scrim z-[59]" onClick={onClose} />
    <div
      className="dlg fixed flex flex-col overflow-hidden"
      role="dialog"
      aria-label="设置"
      style={{
        left: Math.max(12, (window.innerWidth - Math.min(620, window.innerWidth - 24)) / 2),
        top: "calc(var(--topbar-h) + 12px)",
        width: "min(620px, calc(100vw - 24px))",
        height: "min(720px, calc(100dvh - var(--topbar-h) - 28px))",
        maxHeight: "calc(100dvh - var(--topbar-h) - 28px)",
        zIndex: 60,
      }}
    >
      <EscToClose onClose={onClose} />
      <div className="dlg-head">
        <IconGear size={16} className="shrink-0 text-ink-3" />
        <h3 className="dlg-title">设置</h3>
        <span className="dlg-sub">不同身份的 agent 可以用不同模型</span>
        <button className="tool-btn ml-auto" title="关闭" onClick={onClose}><IconClose size={15} /></button>
      </div>

      {err && <p className="px-5 pt-2 text-2xs text-danger" role="alert">{err}</p>}
      {msg && <p className="px-5 pt-2 text-2xs text-accent">{msg}</p>}

      <div className="dlg-body min-h-0 px-5 py-4">
        {!catalog ? (
          <p className="flex items-center gap-2 text-xs text-ink-3">
            <span className="loading-dots" aria-hidden><i /><i /><i /></span>
            加载中…
          </p>
        ) : (
          <>
            {/* P1-04：清洁机第一次打开，先告诉用户“为什么不能生成、去哪配” */}
            {readiness && !readiness.ready && (
              <div className="mb-4 rounded-[7px] bg-well/70 px-3 py-2.5" role="status">
                <div className="text-xs text-ink">还没有可用的模型通道</div>
                <p className="mt-1 text-2xs leading-relaxed text-ink-2">{readiness.hint}</p>
                <button
                  onClick={focusAiChannel}
                  className="btn-primary mt-2 h-7 px-3 text-2xs"
                  data-testid="settings-config-model"
                >
                  配置模型
                </button>
              </div>
            )}
            <div className="mb-2 flex items-baseline gap-2">
              <p className="ph-emboss">模型分配</p>
              {readiness?.ready && (
                <span className="text-2xs text-ink-4">
                  当前可用：{readiness.model || readiness.channels.find((c) => c.ready)?.name}
                </span>
              )}
            </div>
            {/* 表头：角色 / 模型 / 温度。原来温度是挤在角色名下面的 48px 小框，
                5 个角色各一个，看起来像一串坏掉的输入框。 */}
            <div className="model-grid mb-1">
              <span>角色</span>
              <span>模型</span>
              <span className="text-right">温度</span>
            </div>
            {Object.entries(catalog.roles).map(([role, label]) => {
              const key = `model.${role}`;
              const isWeb = (values[key] ?? "") !== "" && catalog.groups?.find((g) => g.id === "web_gateway")
                ?.models.some((m) => m.model === values[key]);
              return (
                <div key={role} className="model-grid model-row">
                  <div className="min-w-0">
                    <div className="truncate text-xs text-ink">{label}</div>
                    {isWeb && <div className="text-2xs text-ink-3">网页版</div>}
                  </div>
                  <select
                    value={values[key] ?? ""}
                    onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
                    aria-label={`${label} 使用的模型`}
                    className="min-w-0"
                  >
                    <option value="">未选择（生成前必须配置）</option>
                    {(catalog.groups?.length
                      ? catalog.groups
                      : [{ id: "all", label: "全部模型", models: catalog.models }]
                    ).map((g) => (
                      <optgroup key={g.id} label={g.label}>
                        {g.models.map((m) => (
                          <option key={`${m.provider}-${m.model}`} value={m.model}>{m.label}</option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <input
                    type="number" min={0} max={2} step={0.1}
                    value={values[`temp.${role}`] ?? (catalog.role_temperature?.[role] ?? "")}
                    onChange={(e) => setValues((v) => ({ ...v, [`temp.${role}`]: e.target.value }))}
                    disabled={isWeb}
                    title={isWeb ? "网页版不支持自定义温度" : "0–2，留空用默认"}
                    aria-label={`${label} 温度`}
                    className="field-xs w-full text-center"
                  />
                </div>
              );
            })}
            <div className="mt-2 text-2xs text-ink-3">
              {catalog.fallback_chain_labels?.length || catalog.fallback_chain?.length
                ? `内置降级链：${(catalog.fallback_chain_labels?.length ? catalog.fallback_chain_labels : catalog.fallback_chain).join(" → ")}`
                : "不预置厂商：每个角色都要选自己的模型，未选时不会偷偷调用任何 Key。"}
            </div>

            {/* 自定义模型（上线必备：用户自己加供应商/模型） */}
            <div className="mt-5 border-t border-line pt-4">
              <div className="mb-2 flex items-center gap-2">
                <p className="ph-emboss">自定义模型</p>
                <span className="text-2xs text-ink-4">{customModels.length} 个</span>
                <button
                  onClick={() => setAddingModel((v) => !v)}
                  className="btn-ghost ml-auto h-7 px-2.5 text-2xs"
                >
                  {addingModel ? "取消" : "+ 添加"}
                </button>
              </div>

              {addingModel && (
                <div className="mb-2 space-y-2 rounded-[7px] bg-well/60 p-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-2xs text-ink-4">预设</span>
                    {PRESETS.map((p) => (
                      <button
                        key={p.id}
                        title={p.hint}
                        onClick={() => setNewModel((v) => ({
                          ...v, provider: p.provider, model: p.model, base_url: p.base_url,
                          label: v.label || p.label,
                        }))}
                        className="btn-ghost h-6 px-2 text-2xs"
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <input placeholder="供应商（如 mygw）" value={newModel.provider}
                      onChange={(e) => setNewModel((v) => ({ ...v, provider: e.target.value }))}
                      className="field-xs w-full" />
                    <input placeholder="模型 ID（如 gpt-4o）" value={newModel.model}
                      onChange={(e) => setNewModel((v) => ({ ...v, model: e.target.value }))}
                      className="field-xs w-full" />
                  </div>
                  <input placeholder="显示名（可选）" value={newModel.label}
                    onChange={(e) => setNewModel((v) => ({ ...v, label: e.target.value }))}
                    className="field-xs w-full" />
                  <input placeholder="Base URL（如 https://api.x.com/v1）" value={newModel.base_url}
                    onChange={(e) => setNewModel((v) => ({ ...v, base_url: e.target.value }))}
                    className="field-xs w-full" />
                  <input placeholder="API Key" type="password" value={newModel.api_key}
                    onChange={(e) => setNewModel((v) => ({ ...v, api_key: e.target.value }))}
                    className="field-xs w-full" />
                  <button onClick={() => void addCustomModel()}
                    className="btn-primary h-8 w-full text-2xs">
                    测试并保存
                  </button>
                  <p className="text-2xs leading-relaxed text-ink-4">
                    保存前会请求一次 {"{BaseURL}"}/models：401/403 直接拒绝，连不上则标“未验证”但允许保存。
                  </p>
                </div>
              )}

              {verifyNote && (
                <p className="mb-2 text-2xs leading-relaxed text-ink-2">{verifyNote}</p>
              )}

              {customModels.length === 0 ? (
                <p className="text-2xs leading-relaxed text-ink-3">还没有自定义模型。加一个就能在上面的模型分配里选到。</p>
              ) : (
                <div className="space-y-1">
                  {customModels.map((it) => (
                    <div key={`${it.provider}-${it.model}`}
                      className="flex items-center gap-2 rounded-[7px] bg-paper/70 px-2.5 py-1.5 shadow-[inset_0_0_0_1px_rgb(229_226_219/0.8)]">
                      <span className="min-w-0 flex-1 truncate text-2xs text-ink">
                        {it.label || it.model}
                        <span className="ml-1 text-ink-4">({it.provider})</span>
                      </span>
                      {it.verified === false && (
                        <span className="shrink-0 text-2xs text-danger" title={it.verify_note || "保存时没连上，生成可能失败"}>
                          未验证
                        </span>
                      )}
                      {it.verified === true && (
                        <span className="shrink-0 text-2xs text-accent" title={it.verify_note || "GET /models 已通过"}>
                          已验证
                        </span>
                      )}
                      <button onClick={() => void removeCustomModel(it.provider, it.model)}
                        className="shrink-0 text-2xs text-ink-3 hover:text-danger">删除</button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* AI 通道（我方 UI：每个平台一张卡，自己决定怎么展示） */}
            <div
              ref={aiChannelRef}
              data-testid="settings-ai-channels"
              tabIndex={-1}
              className={
                "mt-5 border-t border-line pt-4 outline-none transition-shadow " +
                (focusChannel ? "rounded-[7px] ring-2 ring-accent/35 ring-offset-4 ring-offset-paper" : "")
              }
            >
              <div className="mb-1 flex items-baseline gap-2">
                <p className="ph-emboss">AI 通道</p>
                {gateway?.health && (
                  <span className="text-2xs text-ink-4">
                    v{gateway.health.version} · 就绪 {gateway.health.accounts_available ?? 0} 个账号
                  </span>
                )}
              </div>
              <p className="mb-3 text-2xs leading-relaxed text-ink-3">
                用网页版 AI 当生成引擎（不烧 API 额度）。登录一次凭证持久保存，之后不再驱动浏览器。
              </p>

              {!gateway ? (
                <p className="text-2xs text-ink-3">查询中…</p>
              ) : !gateway.enabled ? (
                <div className="rounded-[7px] bg-well/70 px-3 py-2 text-2xs leading-relaxed text-ink-2">
                  未启用。{gateway.hint}
                </div>
              ) : gateway.channels.length === 0 ? (
                <p className="text-2xs text-ink-3">暂无可用平台</p>
              ) : (
                <div className="space-y-1.5">
                  {gateway.channels.map((ch) => (
                    <div key={ch.id} className="list-row py-2">
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{
                          background: ch.state === "已验证可用"
                            ? "rgb(var(--accent))"
                            : ch.state === "已登录未验证"
                              ? "rgb(var(--warn))"
                              : "rgb(var(--line-strong))",
                        }}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline gap-2">
                          <span className="text-xs text-ink">{ch.label}</span>
                          <span className="text-2xs text-ink-3">
                            {ch.state === "已验证可用"
                              ? `${ch.ready} 个已验证可用`
                              : ch.state === "已登录未验证"
                                ? `${ch.logged_in || ch.accounts} 个已登录 · 未验证`
                                : ch.accounts > 0 ? (ch.why || "未登录") : "未添加"}
                          </span>
                        </div>
                        {ch.note && <div className="text-2xs text-ink-4">{ch.note}</div>}
                        {ch.why && ch.state !== "已验证可用" && (
                          <div className="text-2xs" style={{ color: "rgb(var(--warn))" }}>{ch.why}</div>
                        )}
                      </div>
                      <button
                        onClick={() => {
                          if (ch.need_login) void channelLogin(ch);
                          else void channelSetKey(ch);
                        }}
                        disabled={!!webBusy}
                        className="btn-ghost h-7 shrink-0 px-2.5 text-2xs"
                      >
                        {webBusy === `login-${ch.id}` || webBusy === `key-${ch.id}`
                          ? "处理中…"
                          : ch.need_login
                            ? (ch.state === "未登录" ? "登录" : "重新登录")
                            : "填 Key"}
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* 豆包（CLI 扫码）：不依赖 webai2api 网关，走本机 doubao CLI 登录态 */}
              <div className="mt-3 rounded-[7px] bg-well/40 p-2.5" data-testid="settings-doubao-channel">
                <div className="flex items-center gap-2">
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{
                      background: doubaoLoggedIn
                        ? "rgb(var(--accent))"
                        : "rgb(var(--line-strong))",
                    }}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline gap-2">
                      <span className="text-xs text-ink">豆包（CLI 扫码）</span>
                      <span className="text-2xs text-ink-3">
                        {doubaoLoggedIn === null ? "查询中…" : doubaoLoggedIn ? "已登录" : "未登录"}
                      </span>
                    </div>
                    {doubaoDetail && <div className="truncate text-2xs text-ink-4" title={doubaoDetail}>{doubaoDetail}</div>}
                  </div>
                  <button
                    onClick={() => void doubaoLogin()}
                    disabled={!!webBusy}
                    className="btn-ghost h-7 shrink-0 px-2.5 text-2xs"
                  >
                    {webBusy === "login-doubao" ? "处理中…" : doubaoLoggedIn ? "重新登录" : "扫码登录"}
                  </button>
                </div>
                {doubaoQr && (
                  <div className="mt-2 flex flex-col items-center gap-1">
                    <img
                      src={doubaoQr}
                      alt="豆包登录二维码"
                      className="h-[180px] w-[180px] rounded bg-white p-1"
                    />
                    <p className="text-2xs text-ink-3">请用豆包 App 扫码并在手机上确认</p>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
        {dataDir && (
          <div className="mt-4 flex items-center gap-2 border-t border-line/60 pt-2">
            <p className="min-w-0 flex-1 truncate text-2xs text-ink-4" title={dataDir}>
              数据目录：{dataDir}
              {dataDirSource && (
                <span className="ml-1 text-ink-3">
                  （{dataDirSource === "LOCALAPPDATA" ? "默认目录" : dataDirSource === "DATA_DIR" ? "环境变量" : dataDirSource}）
                </span>
              )}
            </p>
            <button
              type="button"
              onClick={() => void openDataDir()}
              disabled={openingDir}
              className="btn-ghost h-6 shrink-0 px-2 text-2xs"
              title="在资源管理器中打开当前数据目录"
            >
              {openingDir ? "打开中…" : "打开数据目录"}
            </button>
          </div>
        )}
      </div>

      <div className="dlg-foot">
        <button onClick={onClose} className="btn-quiet">取消</button>
        <button onClick={() => void save()} disabled={saving} className="btn-primary min-w-[104px]">
          {saving ? "保存中" : "保存设置"}
        </button>
      </div>
    </div>
    </>
  );
}
