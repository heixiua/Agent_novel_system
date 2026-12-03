import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { IconClose, IconGear } from "@/components/icons";

/**
 * 设置面板（借鉴马良/Nove：不同身份 agent 用不同模型）
 *
 * 模型候选来自后端 /settings/models（读 engine/config/providers.json 真源）；
 * 用户选择存 DB /settings，key=model.<role>。
 */
type Catalog = {
  roles: Record<string, string>;
  models: { provider: string; model: string; label: string }[];
  groups?: { id: string; label: string; models: { provider: string; model: string; label: string }[] }[];
  fallback_chain: string[];
  role_temperature: Record<string, number>;
};

export function SettingsPanel({ onClose }: { onClose: () => void }) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [customModels, setCustomModels] = useState<
    { provider: string; model: string; label: string; base_url: string; kind: string; has_key: boolean }[]
  >([]);
  const [addingModel, setAddingModel] = useState(false);
  const [newModel, setNewModel] = useState({ provider: "", model: "", label: "", base_url: "", api_key: "" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [webBusy, setWebBusy] = useState("");  // AI 通道按钮的忙碌态

  // AI 通道网关（webai2api：DeepSeek/Kimi/千问/智谱）
  const [gateway, setGateway] = useState<{
    enabled: boolean;
    hint?: string;
    api_base?: string;
    health?: { status?: string; version?: string; accounts_available?: number; keys_total?: number };
    channels: { id: string; label: string; need_login: boolean; note: string; accounts: number; account_ids?: string[]; ready: number }[];
  } | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [c, s] = await Promise.all([api.getModelCatalog(), api.getSettings()]);
        if (!alive) return;
        setCatalog(c);
        setValues(s.values ?? {});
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
    void loadCustomModels();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function loadCustomModels() {
    try {
      const r = await api.listCustomModels();
      setCustomModels(r.items ?? []);
    } catch { /* 忽略 */ }
  }

  async function addCustomModel() {
    if (!newModel.provider.trim() || !newModel.model.trim()) return;
    setErr(""); setMsg("");
    try {
      await api.addCustomModel({
        provider: newModel.provider.trim(),
        model: newModel.model.trim(),
        label: newModel.label.trim(),
        base_url: newModel.base_url.trim(),
        api_key: newModel.api_key.trim(),
      });
      setNewModel({ provider: "", model: "", label: "", base_url: "", api_key: "" });
      setAddingModel(false);
      setMsg("已添加自定义模型");
      await loadCustomModels();
      const c = await api.getModelCatalog();
      setCatalog(c);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "添加失败");
    }
  }

  async function removeCustomModel(provider: string, model: string) {
    if (!window.confirm(`删除自定义模型 ${model}？`)) return;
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
        if (!r.ok || !r.account_id) throw new Error(r.error || "添加账号失败");
        accountId = r.account_id;
      }
      setMsg(`${ch.label}：请在弹出的浏览器窗口里登录（扫码/账密/验证码）…`);
      await api.aiChannelLogin(accountId);
      // 轮询登录状态（最多 5 分钟）
      for (let i = 0; i < 150; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        const st = await api.aiChannelLoginState(accountId);
        if (st.state === "success") { setMsg(`${ch.label}：登录成功`); break; }
        if (st.state === "failed" || st.state === "timeout") throw new Error(`登录失败：${st.state}`);
      }
      const g = await api.aiChannels();
      setGateway(g);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "登录失败");
    } finally { setWebBusy(""); }
  }

  /** AI 通道：填 Key（cantrust 等免登录平台） */
  async function channelSetKey(ch: { id: string; label: string }) {
    const key = window.prompt(`${ch.label}：请输入 API Key（ctai_ 开头）`);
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

  async function save() {
    setSaving(true); setMsg(""); setErr("");
    try {
      const r = await api.patchSettings(values);
      setMsg(`已保存 ${Object.keys(r.saved).length} 项`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally { setSaving(false); }
  }

  return (
    <div
      className="fixed flex flex-col overflow-hidden"
      style={{
        left: Math.max(12, (window.innerWidth - Math.min(560, window.innerWidth - 24)) / 2),
        top: 70, width: "min(560px, calc(100vw - 24px))", maxHeight: "82dvh",
        background: "rgb(255 254 252)", borderRadius: 12,
        border: "1px solid rgba(51,52,56,.14)", boxShadow: "0 16px 48px rgba(51,52,56,.18)", zIndex: 60,
      }}
    >
      <div className="flex shrink-0 items-center gap-2 px-4 py-2.5" style={{ borderBottom: "1px solid rgb(238 236 230)" }}>
        <IconGear size={15} />
        <span className="text-[15px] font-medium" style={{ color: "rgb(51 52 56)" }}>设置</span>
        <span className="text-2xs text-ink-3">不同身份的 agent 可以使用不同模型</span>
        <button className="tool-btn ml-auto" title="关闭" onClick={onClose}><IconClose size={14} /></button>
      </div>

      {err && <p className="px-4 pt-2 text-2xs text-danger">{err}</p>}
      {msg && <p className="px-4 pt-2 text-2xs text-accent">{msg}</p>}

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {!catalog ? (
          <p className="text-xs text-ink-3">加载中…</p>
        ) : (
          <>
            <p className="mb-3 text-xs font-medium text-ink">模型分配</p>
            {Object.entries(catalog.roles).map(([role, label]) => {
              const key = `model.${role}`;
              const isWeb = (values[key] ?? "") !== "" && catalog.groups?.find((g) => g.id === "web_gateway")
                ?.models.some((m) => m.model === values[key]);
              return (
                <div key={role} className="mb-3 flex items-center gap-3">
                  <div className="w-[150px] shrink-0">
                    <div className="text-xs text-ink">{label}</div>
                    <div className="mt-0.5 flex items-center gap-1 whitespace-nowrap text-2xs text-ink-3">
                      <span>温度</span>
                      <input
                        type="number" min={0} max={2} step={0.1}
                        value={values[`temp.${role}`] ?? (catalog.role_temperature?.[role] ?? "")}
                        onChange={(e) => setValues((v) => ({ ...v, [`temp.${role}`]: e.target.value }))}
                        disabled={isWeb}
                        title={isWeb ? "网页版不支持自定义温度" : "0–2，留空用默认"}
                        className="w-14 rounded border border-line bg-white px-1 py-0.5 text-2xs text-ink disabled:bg-line/30 disabled:text-ink-3"
                      />
                      {isWeb && <span className="text-[10px] text-ink-3" title="网页版不支持自定义温度">·网页版</span>}
                    </div>
                  </div>
                  <select
                    value={values[key] ?? ""}
                    onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
                    className="min-w-0 flex-1 rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink"
                  >
                    <option value="">默认（降级链首档）</option>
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
                </div>
              );
            })}
            <div className="mt-4 text-2xs text-ink-3">
              降级链：{catalog.fallback_chain.join(" → ") || "未配置"}
            </div>

            {/* 自定义模型（上线必备：用户自己加供应商/模型） */}
            <div className="mt-5 border-t border-line pt-4">
              <div className="mb-2 flex items-center gap-2">
                <p className="text-xs font-medium text-ink">自定义模型</p>
                <span className="text-2xs text-ink-3">{customModels.length} 个</span>
                <button
                  onClick={() => setAddingModel((v) => !v)}
                  className="ml-auto rounded border border-line px-2 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                >
                  {addingModel ? "取消" : "+ 添加"}
                </button>
              </div>

              {addingModel && (
                <div className="mb-2 space-y-1.5 rounded-md border border-line p-2">
                  <div className="flex gap-1.5">
                    <input placeholder="供应商（如 mygw）" value={newModel.provider}
                      onChange={(e) => setNewModel((v) => ({ ...v, provider: e.target.value }))}
                      className="min-w-0 flex-1 rounded border border-line px-1.5 py-1 text-2xs" />
                    <input placeholder="模型 ID（如 gpt-4o）" value={newModel.model}
                      onChange={(e) => setNewModel((v) => ({ ...v, model: e.target.value }))}
                      className="min-w-0 flex-1 rounded border border-line px-1.5 py-1 text-2xs" />
                  </div>
                  <input placeholder="显示名（可选）" value={newModel.label}
                    onChange={(e) => setNewModel((v) => ({ ...v, label: e.target.value }))}
                    className="w-full rounded border border-line px-1.5 py-1 text-2xs" />
                  <input placeholder="Base URL（如 https://api.x.com/v1）" value={newModel.base_url}
                    onChange={(e) => setNewModel((v) => ({ ...v, base_url: e.target.value }))}
                    className="w-full rounded border border-line px-1.5 py-1 text-2xs" />
                  <input placeholder="API Key" type="password" value={newModel.api_key}
                    onChange={(e) => setNewModel((v) => ({ ...v, api_key: e.target.value }))}
                    className="w-full rounded border border-line px-1.5 py-1 text-2xs" />
                  <button onClick={() => void addCustomModel()}
                    className="w-full rounded bg-accent px-2 py-1 text-2xs text-white hover:opacity-90">
                    保存
                  </button>
                </div>
              )}

              {customModels.length === 0 ? (
                <p className="text-2xs text-ink-3">还没有自定义模型。加一个就能在上面的模型分配里选到。</p>
              ) : (
                <div className="space-y-1">
                  {customModels.map((it) => (
                    <div key={`${it.provider}-${it.model}`}
                      className="flex items-center gap-2 rounded border border-line px-2 py-1">
                      <span className="min-w-0 flex-1 truncate text-2xs text-ink">
                        {it.label || it.model}
                        <span className="ml-1 text-ink-3">({it.provider})</span>
                      </span>
                      <button onClick={() => void removeCustomModel(it.provider, it.model)}
                        className="shrink-0 text-2xs text-ink-3 hover:text-danger">删除</button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* AI 通道（我方 UI：每个平台一张卡，自己决定怎么展示） */}
            <div className="mt-6 border-t border-line pt-4">
              <div className="mb-1 flex items-baseline gap-2">
                <p className="text-xs font-medium text-ink">AI 通道</p>
                {gateway?.health && (
                  <span className="text-2xs text-ink-3">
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
                <div
                  className="rounded-md px-3 py-2 text-2xs leading-relaxed"
                  style={{ background: "rgb(247 246 242)", color: "rgb(110 104 92)" }}
                >
                  未启用。{gateway.hint}
                </div>
              ) : gateway.channels.length === 0 ? (
                <p className="text-2xs text-ink-3">暂无可用平台</p>
              ) : (
                <div className="space-y-1.5">
                  {gateway.channels.map((ch) => (
                    <div
                      key={ch.id}
                      className="flex items-center gap-3 rounded-md border border-line px-3 py-2"
                    >
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{ background: ch.ready > 0 ? "rgb(52 84 71)" : "rgb(200 197 190)" }}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline gap-2">
                          <span className="text-xs text-ink">{ch.label}</span>
                          <span className="text-2xs text-ink-3">
                            {ch.ready > 0 ? `${ch.ready} 个可用` : ch.accounts > 0 ? "未就绪" : "未添加"}
                          </span>
                        </div>
                        {ch.note && <div className="text-2xs text-ink-3">{ch.note}</div>}
                      </div>
                      <button
                        onClick={() => {
                          if (ch.need_login) void channelLogin(ch);
                          else void channelSetKey(ch);
                        }}
                        disabled={!!webBusy}
                        className="shrink-0 rounded border border-line px-2.5 py-1 text-2xs text-ink-2 hover:bg-line/50 disabled:opacity-40"
                      >
                        {webBusy === `login-${ch.id}` || webBusy === `key-${ch.id}`
                          ? "处理中…"
                          : ch.need_login ? "登录" : "填 Key"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>

      <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line px-4 py-2.5">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-xs text-ink-2 hover:bg-line/60">取消</button>
        <button onClick={() => void save()} disabled={saving}
          className="rounded-md px-4 py-1.5 text-xs text-white disabled:opacity-40"
          style={{ background: "rgb(52 84 71)" }}>
          {saving ? "保存中" : "保存设置"}
        </button>
      </div>
    </div>
  );
}
