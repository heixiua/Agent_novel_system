import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { appConfirm } from "@/features/ui/appDialogs";
import type {
  Asset, ChatMaterial, ChatMessage, ChatRevert, ChatSession, Persona, PersonaInjectionLog,
} from "@/api/types";
import { IconClose, IconDoc, IconGear, IconPlus, IconSparkle } from "@/components/icons";
import { INJECTION_KIND_LABEL, PERSONA_TEMPLATES, SKILL_AGENT } from "./personaTemplates";

/**
 * 统一 AI 会话 · 右侧面板（照旧稿：可拖宽，写作时默认收起）
 *
 * 能力：读全书材料 + 写逐条确认 + 可撤销（用户 2026-12-01 拍板）。
 * 会话挂载当前章 + 正文草稿 → 装配 6 件注入（后端确定性，不靠 AI 自觉）。
 * AI 回复里的写操作提议（PROPOSE）不自动落盘，人点「确认写入」才写 + 备份 + 留痕。
 */
export function ChatPanel({
  bookId,
  chapter,
  draftText,
  onClose,
  onDraftChanged,
  onAssetChanged,
  widthOverride,
  seed,
}: {
  bookId: string;
  chapter: number | null;
  draftText: string;
  onClose: () => void;
  /** 确认写入正文后回调，让工作台刷新 textarea */
  onDraftChanged: (text: string) => void;
  /** 确认写入 canon 后回调，让设定视图重新拉 assets 索引 */
  onAssetChanged?: () => void;
  /** 窄屏抽屉模式：宽度交给外层（100%），不参与拖拽 */
  widthOverride?: string;
  /**
   * 外部预填输入框（旧稿「交给助手」的语义：只填入，不自动发送，人检查后再发）。
   * at 用于区分同一段文字被多次塞入。
   */
  seed?: { text: string; at: number } | null;
}) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sid, setSid] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [reverts, setReverts] = useState<ChatRevert[]>([]);
  const [materials, setMaterials] = useState<Record<string, unknown>>({});
  const [mats, setMats] = useState<ChatMaterial[]>([]);
  const [matsInfo, setMatsInfo] = useState({ budget: 24000, used_chars: 0, included_count: 0 });
  const [matsOpen, setMatsOpen] = useState(false);
  // P2-12：撤销列表默认收起，只保留手动展开/收起。
  // 原「新增改动自动展开 3.2s 再自动收起」会让表头/「撤销最近一次」随 0fr→1fr 动画位移
  // （实测表头 y +130px），破坏性按钮在指针附近移动——已从根上取消自动展开/收起。
  const [revertsOpen, setRevertsOpen] = useState(false);
  const [input, setInput] = useState("");
  // 「交给助手」只预填，不自动发送（旧稿文案：选择后先填入右侧助手，检查后再发送）
  useEffect(() => {
    if (seed?.text) setInput(seed.text);
  }, [seed?.at, seed?.text]);
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState("");
  // 阶段E：自定义 Persona（人设）—— 顶栏齿轮 → 抽屉；技能/智能体绑定 + 关联文档
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [personaAgents, setPersonaAgents] = useState<Record<string, string>>({});
  const [personaOpen, setPersonaOpen] = useState(false);
  const [selectedPersonaId, setSelectedPersonaId] = useState("");
  const [activeAgent, setActiveAgent] = useState("assistant");
  const [lastInjection, setLastInjection] = useState<PersonaInjectionLog | null>(null);
  const [docAssets, setDocAssets] = useState<Asset[]>([]);
  const [pEdit, setPEdit] = useState<
    { id?: string; title: string; prompt: string; agents: string[]; doc_ids: string[] } | null
  >(null);
  const [pBusy, setPBusy] = useState(false);
  // 确认卡：待写入全文是否展开（长文默认折叠，可展开看全文，P2-04）
  const [fullOpen, setFullOpen] = useState<Record<string, boolean>>({});
  const [width, setWidth] = useState(() => {
    // 初始 360，但给正文区留至少 380px（窗口窄时自动收窄）
    const maxByWindow = Math.max(280, window.innerWidth - 320 - 380);
    return Math.max(280, Math.min(360, maxByWindow));
  });
  const drag = useRef(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  async function loadSessions() {
    try {
      const r = await api.listChatSessions(bookId);
      setSessions(r.sessions);
      if (r.sessions.length && !sid) await openSession(r.sessions[0].id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载会话失败");
    }
  }

  async function loadMaterials(id: string) {
    try {
      const r = await api.getChatMaterials(bookId, id);
      setMats(r.items);
      setMatsInfo({ budget: r.budget, used_chars: r.used_chars, included_count: r.included_count });
    } catch {
      setMats([]);
    }
  }

  async function openSession(id: string) {
    setSid(id);
    try {
      const r = await api.getChatSession(bookId, id);
      setMessages(r.messages);
      setReverts(r.reverts);
      setMaterials(r.session.materials ?? {});
      await loadMaterials(id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取会话失败");
    }
  }

  async function toggleMaterial(key: string) {
    if (!sid) return;
    const disabled = new Set(
      Array.isArray(materials.disabled_materials)
        ? (materials.disabled_materials as unknown[]).map(String)
        : [],
    );
    if (disabled.has(key)) disabled.delete(key);
    else disabled.add(key);
    const next = { ...materials, disabled_materials: [...disabled] };
    try {
      const r = await api.patchChatSession(bookId, sid, { materials: next });
      setMaterials(r.materials);
      await loadMaterials(sid);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "更新材料失败");
    }
  }

  async function newSession() {
    try {
      const r = await api.createChatSession(bookId, {
        title: chapter ? `第${chapter}章 创作会话` : "新会话",
        materials: { chapter, draft_text: draftText, disabled_materials: [] },
      });
      await loadSessions();
      await openSession(r.session_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "新建会话失败");
    }
  }

  async function deleteSession(id: string) {
    if (!(await appConfirm("删除这个会话及全部消息？不可撤销。", {
      title: "删除会话",
      confirmText: "删除",
      tone: "danger",
    }))) return;
    try {
      await api.chatDeleteSession(bookId, id);
      if (sid === id) { setSid(""); setMessages([]); setReverts([]); }
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除会话失败");
    }
  }

  async function loadPersonas() {
    try {
      const r = await api.listChatPersonas(bookId);
      setPersonas(r.personas);
      setPersonaAgents(r.agents);
    } catch {
      /* 人设接口异常不阻断会话主流程 */
    }
  }

  async function savePersona() {
    if (!pEdit || pBusy) return;
    const title = pEdit.title.trim();
    const prompt = pEdit.prompt.trim();
    if (!title || !prompt) {
      setErr("人设标题和提示词都不能为空");
      return;
    }
    setPBusy(true);
    try {
      if (pEdit.id) {
        const r = await api.updateChatPersona(bookId, pEdit.id, {
          title, prompt, agents: pEdit.agents, doc_ids: pEdit.doc_ids,
        });
        setPersonas((ps) => ps.map((p) => (p.id === r.persona.id ? r.persona : p)));
      } else {
        const r = await api.createChatPersona(bookId, {
          title, prompt, agents: pEdit.agents, doc_ids: pEdit.doc_ids,
        });
        setPersonas((ps) => [...ps, r.persona]);
        setSelectedPersonaId(r.persona.id);
      }
      setPEdit(null);
      await loadPersonas();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存人设失败");
    } finally {
      setPBusy(false);
    }
  }

  async function removePersona(id: string) {
    if (!(await appConfirm("删除这个人设？不可撤销。", {
      title: "删除人设",
      confirmText: "删除",
      tone: "danger",
    }))) return;
    try {
      await api.deleteChatPersona(bookId, id);
      if (selectedPersonaId === id) setSelectedPersonaId("");
      await loadPersonas();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除人设失败");
    }
  }

  async function duplicatePersona(id: string) {
    try {
      const r = await api.duplicateChatPersona(bookId, id);
      await loadPersonas();
      setPEdit({
        id: r.persona.id, title: r.persona.title, prompt: r.persona.prompt,
        agents: [...r.persona.agents], doc_ids: [...r.persona.doc_ids],
      });
    } catch (e) {
      setErr(e instanceof Error ? e.message : "复制人设失败");
    }
  }

  async function send() {
    const text = input.trim();
    if (!text || !sid || sending) return;
    setSending(true);
    setErr("");
    setInput("");
    // 乐观插入用户消息
    setMessages((m) => [...m, { id: "tmp-" + Date.now(), role: "user", content: text, run_id: "", proposed: [], created_at: null }]);
    const sendAgent = activeAgent;
    try {
      const r = await api.postChatMessage(bookId, sid, text, {
        agent: sendAgent,
        persona_id: selectedPersonaId,
      });
      setMessages((m) => [
        ...m.filter((x) => !x.id.startsWith("tmp-")),
        ...(r.user_message ? [r.user_message] : []),
        r.message,
      ]);
      if (r.injection_log) setLastInjection(r.injection_log);
      if (r.persona) {
        setSessions((ss) => ss.map((s) => (s.id === sid ? { ...s, persona: r.persona!.title } : s)));
      }
      setActiveAgent("assistant");
      if (r.rejected_proposals?.length) {
        setErr(`已拦截 ${r.rejected_proposals.length} 条非法写操作提议`);
      }
      if (r.materials_used) {
        setMats(r.materials_used.items);
        setMatsInfo({
          budget: r.materials_used.budget,
          used_chars: r.materials_used.used_chars,
          included_count: r.materials_used.included_count,
        });
      }
      // 更新会话标题（首条消息）
    } catch (e) {
      setErr(e instanceof Error ? e.message : "发送失败");
      setMessages((m) => m.filter((x) => !x.id.startsWith("tmp-")));
    } finally {
      setSending(false);
    }
  }

  async function confirm(mid: string) {
    try {
      const r = await api.confirmChatProposal(bookId, mid);
      setMessages((m) => m.map((x) => {
        if (x.id !== mid) return x;
        const rest = x.proposed.slice(1);
        return { ...x, proposed: rest };
      }));
      if (r.written_to.startsWith("chapters/")) {
        const rc = await api.readChapter(bookId, chapter ?? 1);
        onDraftChanged(rc.text);
      }
      if (r.written_to.startsWith("canon/")) {
        onAssetChanged?.();
      }
      await openSession(sid!);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "确认写入失败");
    }
  }

  async function undo(rid: string) {
    try {
      await api.undoChatRevert(bookId, rid);
      // 0 章书/撤销的是 canon 时没有当前正文可刷：读章失败不能反过来报“撤销失败”。
      try {
        const rc = await api.readChapter(bookId, chapter ?? 1);
        onDraftChanged(rc.text);
      } catch { /* 没有这一章，撤销本身已经成功 */ }
      await openSession(sid!);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    }
  }

  useEffect(() => { void loadSessions(); /* eslint-disable-next-line */ }, [bookId]);
  useEffect(() => {
    void loadPersonas();
    api.listAssets(bookId)
      .then((r) => setDocAssets(r.assets))
      .catch(() => setDocAssets([]));
    /* eslint-disable-next-line */
  }, [bookId]);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
  // 切会话时先收起，避免上一会话的撤销列表带过来。
  useEffect(() => {
    setRevertsOpen(false);
  }, [sid]);

  function toggleReverts() {
    setRevertsOpen((v) => !v);
  }
  useEffect(() => {
    const move = (e: MouseEvent) => {
      if (!drag.current) return;
      // 上限同时受窗口宽度约束：给正文区留至少 380px
      const maxByWindow = Math.max(280, window.innerWidth - 320 - 380);
      setWidth(Math.max(280, Math.min(Math.min(560, maxByWindow), window.innerWidth - e.clientX)));
    };
    const up = () => { drag.current = false; document.body.style.cursor = ""; };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, []);

  // 窗口变窄时自动收窄面板，避免把正文挤成竖排
  useEffect(() => {
    const onResize = () => {
      const maxByWindow = Math.max(280, window.innerWidth - 320 - 380);
      setWidth((w) => Math.max(280, Math.min(w, Math.min(560, maxByWindow))));
    };
    window.addEventListener("resize", onResize);
    onResize();
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const cur = sessions.find((s) => s.id === sid);

  // 生效人设预览（与后端 resolve_persona 同序：显式选用 > 自定义绑定本 Agent 最近更新 > 官方模板绑定）
  const customHits = personas
    .filter((p) => !p.official && p.agents.includes(activeAgent))
    .sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
  const autoPersona = customHits[0] || personas.find((p) => p.official && p.agents.includes(activeAgent)) || null;
  const effectivePersona = selectedPersonaId
    ? personas.find((p) => p.id === selectedPersonaId) || null
    : autoPersona;

  // 4 个技能快捷入口（对齐旧稿 AI 会话：开书/续写同步/去AI味/章节诊断）
  // 只预填消息，不自动发送——人可改、可确认，符合 T1。
  const SKILLS: { key: string; label: string; prompt: string; title: string }[] = [
    {
      key: "open_book",
      label: "开书",
      title: "全套开书：会消耗较多 token，先确认再做",
      prompt: "帮我做全套开书：先给出题材方向，再依次规划总纲、设定、卷纲与章纲。这一步只出规划方案，不要立即写入任何文件，等我确认。",
    },
    {
      key: "continue_sync",
      label: "续写并同步",
      title: "按章纲续写下一章，写完让章纲对上",
      prompt: "按当前章纲续写下一章正文，写完后告诉我需要同步哪些章纲变化。先给出正文草案，不要直接改文件，等我确认。",
    },
    {
      key: "deai",
      label: "去AI味",
      title: "只做减法：清模板词句，不改剧情",
      prompt: "对当前章做去AI味：清掉模板化词句和空泛总结，只做减法，不改剧情、不加细节。先给出修改建议，不要直接改文件，等我确认。",
    },
    {
      key: "diagnose",
      label: "章节诊断",
      title: "诊断节奏/冲突/爽点/人物言行",
      prompt: "诊断当前章质量：开篇抓力、冲突与节奏、爽点密度、章末钩子、人物言行、与章纲设定是否矛盾。只诊断，不改任何文件。",
    },
  ];

  return (
    <aside
      className="relative flex h-full shrink-0 flex-col overflow-hidden border-l border-line bg-sidebar"
      style={{ width: widthOverride ?? width }}
    >
      {/* 左边缘拖拽条（相对 aside 定位，加宽到 8px 便于抓取） */}
      {!widthOverride && (
        <div
          className="absolute -left-1 top-0 z-20 h-full w-2 cursor-col-resize hover:bg-accent/60"
          title="拖动调整宽度"
          onMouseDown={() => { drag.current = true; document.body.style.cursor = "col-resize"; }}
        />
      )}
      {/* 顶栏（照旧稿：智能体 + 模型 + 会话历史 + 新建 + 关闭） */}
      <div className="flex shrink-0 items-center gap-2 border-b border-line px-3 py-2.5">
        <IconSparkle size={14} />
        <span className="truncate text-xs font-medium text-ink">{cur?.persona || "默认智能体"}</span>
        <button className="tool-btn" title="智能体人设（齿轮）" aria-label="智能体人设设置" onClick={() => setPersonaOpen(true)}>
          <IconGear size={13} />
        </button>
        {cur?.model && <span className="text-2xs text-ink-3">{cur.model}</span>}
        <div className="ml-auto flex items-center gap-1">
          <button className="tool-btn" title="会话历史" onClick={() => void loadSessions()}>
            <IconDoc size={13} />
          </button>
          <button className="tool-btn" title="新建会话" onClick={() => void newSession()}>
            <IconPlus size={13} />
          </button>
          <button className="tool-btn" title="关闭" onClick={onClose}>
            <IconClose size={13} />
          </button>
        </div>
      </div>

      {/* 会话切换 */}
      {sessions.length > 0 && (
        <div className="flex shrink-0 gap-1 overflow-x-auto border-b border-line px-2 py-1.5">
          {sessions.map((s) => (
            <div key={s.id} className="group relative shrink-0">
              <button
                onClick={() => void openSession(s.id)}
                className={`block truncate rounded px-2 py-0.5 pr-5 text-2xs ${s.id === sid ? "bg-active text-accent" : "text-ink-3 hover:bg-line/60"}`}
                title={s.title}
              >
                {s.title.slice(0, 14)}
              </button>
              <button
                onClick={(e) => { e.stopPropagation(); void deleteSession(s.id); }}
                className="absolute right-0.5 top-0 hidden rounded px-1 text-2xs text-ink-3 hover:text-danger group-hover:block"
                title="删除会话"
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}

      {/* 4 技能快捷入口（照旧稿，点击预填消息，不自动发送） */}
      <div className="flex shrink-0 flex-wrap gap-1 border-b border-line px-2.5 py-1.5">
        <span className="self-center text-2xs text-ink-3">技能</span>
        {SKILLS.map((s) => (
          <button
            key={s.key}
            title={s.title}
            onClick={() => {
              setInput(s.prompt);
              setActiveAgent(SKILL_AGENT[s.key] || "assistant");
              document.querySelector<HTMLTextAreaElement>("[data-chat-input]")?.focus();
            }}
            className={`rounded-full border px-2 py-0.5 text-2xs transition-colors ${
              activeAgent === (SKILL_AGENT[s.key] || "assistant")
                ? "border-accent bg-active text-accent"
                : "border-line bg-white text-ink-2 hover:border-accent hover:text-accent"
            }`}
          >
            {s.label}
          </button>
        ))}
      </div>

      {/* 已挂载材料清单：0 章也显示书级材料，可逐项取消 */}
      <div className="shrink-0 border-b border-line px-2.5 py-1.5">
        <button
          type="button"
          onClick={() => setMatsOpen((v) => !v)}
          className="flex w-full items-center gap-2 text-left text-2xs text-ink-3 hover:text-ink-2"
          aria-expanded={matsOpen}
        >
          <span className="font-medium text-ink-2">材料清单</span>
          <span>{matsInfo.included_count} 项 · {matsInfo.used_chars}/{matsInfo.budget} 字</span>
          <span className="ml-auto">{matsOpen ? "收起" : "查看/勾选"}</span>
        </button>
        {matsOpen && (
          <div className="mt-1.5 max-h-44 space-y-1 overflow-y-auto">
            {mats.length === 0 && <p className="text-2xs text-ink-3">当前没有可挂载的书级文件。</p>}
            {mats.map((m) => {
              const state = m.missing
                ? "缺失"
                : !m.selected
                  ? "未挂载"
                  : m.truncated
                    ? `已截断 ${m.included_chars}/${m.chars} 字`
                    : `${m.included_chars} 字`;
              return (
                <label key={m.key} className="flex cursor-pointer items-start gap-1.5 text-2xs text-ink-2">
                  <input
                    type="checkbox"
                    checked={m.selected && !m.missing}
                    disabled={m.missing}
                    onChange={() => void toggleMaterial(m.key)}
                    className="mt-0.5 h-3 w-3 shrink-0 accent-[rgb(52,84,71)]"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{m.label}</span>
                    <span className="block truncate text-ink-3" title={m.path}>
                      {m.path} · {state}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        )}
      </div>

      {err && (
        <div className="shrink-0 bg-danger/10 px-3 py-1 text-2xs text-danger" onClick={() => setErr("")}>
          {err}（点击关闭）
        </div>
      )}

      {/* 消息流 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {!sid && (
          <div className="text-xs leading-relaxed text-ink-3">
            还没有会话。点右上角 ＋ 新建，AI 会读取当前章正文与已装配材料。
            <br /><br />
            写操作需你逐条确认，每步可撤销。
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`mb-3 ${m.role === "user" ? "pl-6" : ""}`}>
            <div className="mb-1 text-2xs text-ink-3">
              {m.role === "user" ? "我" : m.role === "tool" ? `工具 · ${m.run_id || "结果"}` : cur?.persona || "AI"}
            </div>
            <div
              className={`whitespace-pre-wrap rounded-md px-3 py-2 text-xs leading-relaxed ${
                m.role === "user" ? "bg-active text-ink" : m.role === "tool" ? "bg-line/40 text-ink-2" : "bg-white text-ink"
              }`}
              style={{ border: "1px solid rgb(var(--well))" }}
            >
              {m.content}
            </div>
            {/* 待确认写操作（逐条） */}
            {m.proposed?.length > 0 && (() => {
              const prop = m.proposed[0];
              const guard = prop.guard;
              const open = !!fullOpen[m.id];
              const tooLong = prop.content.length > 400;
              return (
              <div className="mt-1.5 rounded-md border border-accent/40 bg-active/40 px-3 py-2">
                <div className="mb-1 text-2xs font-medium text-accent">
                  待确认写操作 · {prop.op} → {prop.target}
                </div>
                {prop.reason && <div className="mb-1.5 text-2xs text-ink-2">理由：{prop.reason}</div>}
                {prop.note && <div className="mb-1.5 text-2xs text-accent">{prop.note}</div>}

                {/* 角色改名守卫：后端默认阻断，确认卡先把风险摆出来 */}
                {guard && !guard.ok && (
                  <div className="mb-1.5 rounded border border-danger/40 bg-danger/10 px-2 py-1.5 text-2xs text-danger">
                    {guard.reason || "检测到角色名整体变化，需明确确认后才能写入"}
                  </div>
                )}
                {/* 伏笔条目 diff：已有 F 编号正文变化逐条列出，不静默替换 */}
                {guard?.f_changed?.length ? (
                  <div className="mb-1.5 space-y-1 rounded border border-line bg-white/60 px-2 py-1.5 text-2xs">
                    <div className="font-medium text-ink-2">伏笔条目变化（{guard.f_changed.length}）：</div>
                    {guard.f_changed.map((f) => (
                      <div key={f.f} className="text-ink-2">
                        <span className="font-medium text-accent">{f.f}</span>
                        <div className="text-ink-3">旧：{f.old}</div>
                        <div className="text-ink-2">新：{f.new}</div>
                      </div>
                    ))}
                  </div>
                ) : null}

                <div className="max-h-24 overflow-y-auto whitespace-pre-wrap font-serif text-2xs text-ink-2">
                  {open ? prop.content : `${prop.content.slice(0, 400)}${tooLong ? "…" : ""}`}
                </div>
                {tooLong && (
                  <button
                    type="button"
                    onClick={() => setFullOpen((s) => ({ ...s, [m.id]: !open }))}
                    className="mt-1 text-2xs text-accent hover:underline"
                  >
                    {open ? "收起全文" : `展开全文（${prop.content.length} 字）`}
                  </button>
                )}
                <div className="mt-2 flex gap-2">
                  <button
                    onClick={() => void confirm(m.id)}
                    className="rounded bg-accent px-2.5 py-1 text-2xs text-white"
                  >确认写入</button>
                  <button
                    onClick={() => setMessages((ms) => ms.map((x) => x.id === m.id ? { ...x, proposed: x.proposed.slice(1) } : x))}
                    className="rounded px-2.5 py-1 text-2xs text-ink-2 hover:bg-line/60"
                  >忽略</button>
                </div>
              </div>
              );
            })()}
          </div>
        ))}

        <div ref={bottomRef} />
      </div>

      {/* 撤销记录：表头行固定在原位；列表是向上浮出的浮层，不参与文档流，
          展开/收起只改浮层可见性，外层高度恒为表头行高度（P2-12 位移修复）。 */}
      {reverts.length > 0 && (
        <div className="relative shrink-0 border-t border-line bg-paper px-3 py-1.5">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={toggleReverts}
              aria-expanded={revertsOpen}
              aria-controls="chat-revert-list"
              className="flex min-w-0 flex-1 items-center gap-2 rounded px-1 py-1 text-left text-2xs text-ink-3 transition-colors hover:bg-line/40 hover:text-ink-2"
              title={revertsOpen ? "收起改动记录" : "展开改动记录"}
            >
              <span className="font-medium">可撤销的改动</span>
              <span className="rounded-full bg-line/70 px-1.5 py-0.5 text-2xs text-ink-2">{reverts.length}</span>
              <svg
                className={`ml-auto h-3 w-3 shrink-0 transition-transform duration-300 ${revertsOpen ? "rotate-180" : ""}`}
                viewBox="0 0 16 16" fill="none" aria-hidden="true"
              >
                <path d="M3.5 6 8 10.5 12.5 6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            {/* B-2：第一次点「撤销」就必须真的撤销；不能先展开记录再点第二次。 */}
            <button
              type="button"
              onClick={() => void undo(reverts[0].id)}
              aria-label="撤销最近一次改动"
              className="shrink-0 rounded px-1.5 py-0.5 text-2xs text-danger hover:bg-danger/10"
            >撤销最近一次</button>
          </div>
          {revertsOpen && (
            <div
              id="chat-revert-list"
              role="menu"
              className="absolute bottom-full left-0 right-0 z-20 mb-1 rounded-md border border-line bg-paper/95 p-2 shadow-[0_-8px_24px_rgba(0,0,0,0.10)]"
            >
              <div className="max-h-40 overflow-y-auto">
                {reverts.map((r) => (
                  <div key={r.id} className="mb-1 flex items-center gap-2 text-2xs text-ink-2 last:mb-0">
                    <span className="min-w-0 flex-1 truncate" title={r.target_path}>{r.target_path}</span>
                    <button
                      onClick={() => void undo(r.id)}
                      className="shrink-0 rounded px-1.5 py-0.5 text-danger hover:bg-danger/10"
                    >撤销</button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 输入区 */}
      <div className="shrink-0 border-t border-line p-2.5">
        {(activeAgent !== "assistant" || selectedPersonaId) && (
          <div className="mb-1.5 flex items-center gap-1.5 text-2xs text-ink-3">
            <span className="min-w-0 flex-1 truncate">
              本次发送：{personaAgents[activeAgent] || activeAgent}
              {effectivePersona ? ` · 人设「${effectivePersona.title}」` : " · 默认人设"}
            </span>
            <button
              type="button"
              onClick={() => { setActiveAgent("assistant"); setSelectedPersonaId(""); }}
              className="shrink-0 underline hover:text-ink-2"
            >恢复默认</button>
          </div>
        )}
        {lastInjection && (
          <div className="mb-1.5 truncate text-2xs text-ink-3" title={`system_sha256 ${lastInjection.system_sha256}`}>
            注入顺序：{lastInjection.order.map((k) => INJECTION_KIND_LABEL[k] || k).join(" → ")}
            {lastInjection.persona_title ? ` · 人设「${lastInjection.persona_title}」` : ""}
            {lastInjection.docs?.length ? ` · 关联文档 ${lastInjection.docs.length} 篇` : ""}
          </div>
        )}
        <textarea
          data-chat-input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(); } }}
          placeholder="说要做什么，或选一个技能…（Enter 发送，Shift+Enter 换行）"
          className="mb-2 w-full resize-none rounded-md border border-line bg-white px-2.5 py-2 text-xs text-ink outline-none placeholder:text-ink-3 focus:border-accent"
          rows={3}
        />
        <button
          onClick={() => void send()}
          disabled={!input.trim() || !sid || sending}
          className="w-full rounded-md bg-accent py-1.5 text-xs font-medium text-white disabled:opacity-40"
        >
          {sending ? "思考中…" : "发送"}
        </button>
      </div>

      {/* 阶段E：智能体人设抽屉（顶栏齿轮打开）：官方 5 模板 + 自定义增删改 + 绑定 Agent + 关联文档 */}
      {personaOpen && (
        <>
          <div className="absolute inset-0 z-20 bg-ink/10" onClick={() => { setPersonaOpen(false); setPEdit(null); }} />
          <div className="absolute inset-y-0 right-0 z-30 flex w-[320px] max-w-full flex-col border-l border-line bg-paper">
            <div className="flex shrink-0 items-center gap-2 border-b border-line px-3 py-2.5">
              <span className="text-xs font-medium text-ink">智能体人设</span>
              <span className="text-2xs text-ink-3">
                官方 {personas.filter((p) => p.official).length} · 自定义 {personas.filter((p) => !p.official).length}
              </span>
              <div className="ml-auto flex items-center gap-1">
                <button
                  className="tool-btn"
                  title="新建人设"
                  onClick={() => setPEdit({ title: "", prompt: "", agents: [], doc_ids: [] })}
                >
                  <IconPlus size={13} />
                </button>
                <button
                  className="tool-btn"
                  title="关闭"
                  onClick={() => { setPersonaOpen(false); setPEdit(null); }}
                >
                  <IconClose size={13} />
                </button>
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2.5">
              {pEdit ? (
                <div className="flex flex-col gap-2">
                  <label className="text-2xs text-ink-3">
                    标题
                    <input
                      value={pEdit.title}
                      maxLength={60}
                      onChange={(e) => setPEdit({ ...pEdit, title: e.target.value })}
                      className="mt-1 w-full rounded border border-line bg-white px-2 py-1 text-xs text-ink outline-none focus:border-accent"
                      placeholder="如：我的去AI味写法"
                    />
                  </label>
                  <label className="text-2xs text-ink-3">
                    提示词（注入在最前）
                    <textarea
                      value={pEdit.prompt}
                      maxLength={8000}
                      rows={9}
                      onChange={(e) => setPEdit({ ...pEdit, prompt: e.target.value })}
                      className="mt-1 w-full resize-y rounded border border-line bg-white px-2 py-1 text-xs leading-relaxed text-ink outline-none focus:border-accent"
                      placeholder="写给模型的人设与写法要求"
                    />
                  </label>
                  <div>
                    <p className="mb-1 text-2xs text-ink-3">绑定智能体（绑定哪一个，就在哪个入口自动生效）</p>
                    <div className="flex flex-wrap gap-x-3 gap-y-1">
                      {Object.entries(personaAgents).map(([k, label]) => (
                        <label key={k} className="flex cursor-pointer items-center gap-1 text-2xs text-ink-2">
                          <input
                            type="checkbox"
                            checked={pEdit.agents.includes(k)}
                            onChange={(e) => setPEdit({
                              ...pEdit,
                              agents: e.target.checked
                                ? [...pEdit.agents, k]
                                : pEdit.agents.filter((x) => x !== k),
                            })}
                            className="h-3 w-3 accent-[rgb(52,84,71)]"
                          />
                          {label}
                        </label>
                      ))}
                    </div>
                  </div>
                  <div>
                    <p className="mb-1 text-2xs text-ink-3">关联文档（注入在末尾，仅作参考数据）</p>
                    <div className="max-h-28 space-y-1 overflow-y-auto rounded border border-line bg-white/60 px-2 py-1.5">
                      {docAssets.length === 0 ? (
                        <p className="text-2xs text-ink-3">本书暂无可选资产文档。</p>
                      ) : docAssets.map((a) => (
                        <label key={a.id} className="flex cursor-pointer items-start gap-1.5 text-2xs text-ink-2">
                          <input
                            type="checkbox"
                            checked={pEdit.doc_ids.includes(a.id)}
                            onChange={(e) => setPEdit({
                              ...pEdit,
                              doc_ids: e.target.checked
                                ? [...pEdit.doc_ids, a.id]
                                : pEdit.doc_ids.filter((x) => x !== a.id),
                            })}
                            className="mt-0.5 h-3 w-3 shrink-0 accent-[rgb(52,84,71)]"
                          />
                          <span className="min-w-0 flex-1 truncate">
                            {a.name}
                            <span className="ml-1 text-ink-3">{a.kind}</span>
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => void savePersona()}
                      disabled={pBusy}
                      className="rounded bg-accent px-2.5 py-1 text-2xs text-white disabled:opacity-40"
                    >
                      {pBusy ? "保存中…" : "保存"}
                    </button>
                    <button
                      onClick={() => setPEdit(null)}
                      className="rounded px-2.5 py-1 text-2xs text-ink-2 hover:bg-line/60"
                    >
                      取消
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <p className="mb-1.5 text-2xs font-medium text-ink-2">官方模板</p>
                  <ul className="mb-3 flex flex-col gap-1.5">
                    {PERSONA_TEMPLATES.map((t) => {
                      const p = personas.find((x) => x.id === t.id);
                      const on = selectedPersonaId === t.id;
                      return (
                        <li key={t.id} className="rounded border border-line bg-white/60 px-2 py-1.5">
                          <div className="flex items-center gap-1.5">
                            <span className="text-2xs font-medium text-ink">{t.title}</span>
                            {on && <span className="rounded bg-active px-1 text-2xs text-accent">已选</span>}
                            <div className="ml-auto flex items-center gap-1">
                              <button
                                onClick={() => setSelectedPersonaId(on ? "" : t.id)}
                                className="rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                              >
                                {on ? "取消选用" : "选用"}
                              </button>
                              <button
                                onClick={() => p && void duplicatePersona(p.id)}
                                className="rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                              >
                                复制为自定义
                              </button>
                            </div>
                          </div>
                          <p className="mt-0.5 text-2xs text-ink-3">{t.desc}</p>
                        </li>
                      );
                    })}
                  </ul>

                  <p className="mb-1.5 text-2xs font-medium text-ink-2">自定义</p>
                  {personas.filter((p) => !p.official).length === 0 ? (
                    <p className="text-2xs leading-relaxed text-ink-3">
                      还没有自定义人设。点右上角 ＋ 新建，或从官方模板「复制为自定义」。
                    </p>
                  ) : (
                    <ul className="flex flex-col gap-1.5">
                      {personas.filter((p) => !p.official).map((p) => {
                        const on = selectedPersonaId === p.id;
                        return (
                          <li key={p.id} className="rounded border border-line bg-white/60 px-2 py-1.5">
                            <div className="flex items-center gap-1.5">
                              <span className="truncate text-2xs font-medium text-ink">{p.title}</span>
                              {on && <span className="rounded bg-active px-1 text-2xs text-accent">已选</span>}
                              <div className="ml-auto flex shrink-0 items-center gap-1">
                                <button
                                  onClick={() => setSelectedPersonaId(on ? "" : p.id)}
                                  className="rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                                >
                                  {on ? "取消选用" : "选用"}
                                </button>
                                <button
                                  onClick={() => setPEdit({
                                    id: p.id, title: p.title, prompt: p.prompt,
                                    agents: [...p.agents], doc_ids: [...p.doc_ids],
                                  })}
                                  className="rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                                >
                                  编辑
                                </button>
                                <button
                                  onClick={() => void duplicatePersona(p.id)}
                                  className="rounded border border-line px-1.5 py-0.5 text-2xs text-ink-2 hover:bg-line/50"
                                >
                                  复制
                                </button>
                                <button
                                  onClick={() => void removePersona(p.id)}
                                  className="rounded border border-line px-1.5 py-0.5 text-2xs text-danger hover:bg-danger/10"
                                >
                                  删除
                                </button>
                              </div>
                            </div>
                            <p className="mt-0.5 truncate text-2xs text-ink-3">
                              {p.agents.length
                                ? `绑定：${p.agents.map((k) => personaAgents[k] || k).join(" / ")}`
                                : "未绑定智能体（只能手动选用）"}
                              {p.doc_ids.length ? ` · 关联文档 ${p.doc_ids.length} 篇` : ""}
                            </p>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </>
              )}
            </div>
          </div>
        </>
      )}
    </aside>
  );
}
