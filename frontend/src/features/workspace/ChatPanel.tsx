import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import type { ChatMessage, ChatRevert, ChatSession } from "@/api/types";
import { IconClose, IconDoc, IconPlus, IconSparkle } from "@/components/icons";

/**
 * 统一 AI 会话 · 右侧面板（照马良：可拖宽，写作时默认收起）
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
  widthOverride,
  seed,
}: {
  bookId: string;
  chapter: number | null;
  draftText: string;
  onClose: () => void;
  /** 确认写入正文后回调，让工作台刷新 textarea */
  onDraftChanged: (text: string) => void;
  /** 窄屏抽屉模式：宽度交给外层（100%），不参与拖拽 */
  widthOverride?: string;
  /**
   * 外部预填输入框（马良「交给助手」的语义：只填入，不自动发送，人检查后再发）。
   * at 用于区分同一段文字被多次塞入。
   */
  seed?: { text: string; at: number } | null;
}) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sid, setSid] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [reverts, setReverts] = useState<ChatRevert[]>([]);
  const [input, setInput] = useState("");
  // 「交给助手」只预填，不自动发送（马良文案：选择后先填入右侧助手，检查后再发送）
  useEffect(() => {
    if (seed?.text) setInput(seed.text);
  }, [seed?.at, seed?.text]);
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState("");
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

  async function openSession(id: string) {
    setSid(id);
    try {
      const r = await api.getChatSession(bookId, id);
      setMessages(r.messages);
      setReverts(r.reverts);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取会话失败");
    }
  }

  async function newSession() {
    try {
      const r = await api.createChatSession(bookId, {
        title: chapter ? `第${chapter}章 创作会话` : "新会话",
        materials: { chapter, draft_text: draftText },
      });
      await loadSessions();
      await openSession(r.session_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "新建会话失败");
    }
  }

  async function deleteSession(id: string) {
    if (!window.confirm("删除这个会话及全部消息？不可撤销。")) return;
    try {
      await api.chatDeleteSession(bookId, id);
      if (sid === id) { setSid(""); setMessages([]); setReverts([]); }
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除会话失败");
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
    try {
      const r = await api.postChatMessage(bookId, sid, text);
      setMessages((m) => [
        ...m.filter((x) => !x.id.startsWith("tmp-")),
        ...(r.user_message ? [r.user_message] : []),
        r.message,
      ]);
      if (r.rejected_proposals?.length) {
        setErr(`已拦截 ${r.rejected_proposals.length} 条非法写操作提议`);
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
      await openSession(sid!);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "确认写入失败");
    }
  }

  async function undo(rid: string) {
    try {
      await api.undoChatRevert(bookId, rid);
      const rc = await api.readChapter(bookId, chapter ?? 1);
      onDraftChanged(rc.text);
      await openSession(sid!);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    }
  }

  useEffect(() => { void loadSessions(); /* eslint-disable-next-line */ }, [bookId]);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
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

  // 4 个技能快捷入口（对齐马良 AI 会话：开书/续写同步/去AI味/章节诊断）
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
      {/* 顶栏（照马良：智能体 + 模型 + 会话历史 + 新建 + 关闭） */}
      <div className="flex shrink-0 items-center gap-2 border-b border-line px-3 py-2.5">
        <IconSparkle size={14} />
        <span className="truncate text-xs font-medium text-ink">{cur?.persona || "默认智能体"}</span>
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

      {/* 4 技能快捷入口（照马良，点击预填消息，不自动发送） */}
      <div className="flex shrink-0 flex-wrap gap-1 border-b border-line px-2.5 py-1.5">
        <span className="self-center text-2xs text-ink-3">技能</span>
        {SKILLS.map((s) => (
          <button
            key={s.key}
            title={s.title}
            onClick={() => { setInput(s.prompt); document.querySelector<HTMLTextAreaElement>("[data-chat-input]")?.focus(); }}
            className="rounded-full border border-line bg-white px-2 py-0.5 text-2xs text-ink-2 transition-colors hover:border-accent hover:text-accent"
          >
            {s.label}
          </button>
        ))}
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
              style={{ border: "1px solid rgb(238 236 230)" }}
            >
              {m.content}
            </div>
            {/* 待确认写操作（逐条） */}
            {m.proposed?.length > 0 && (
              <div className="mt-1.5 rounded-md border border-accent/40 bg-active/40 px-3 py-2">
                <div className="mb-1 text-2xs font-medium text-accent">
                  待确认写操作 · {m.proposed[0].op} → {m.proposed[0].target}
                </div>
                {m.proposed[0].reason && <div className="mb-1.5 text-2xs text-ink-2">理由：{m.proposed[0].reason}</div>}
                <div className="max-h-24 overflow-y-auto whitespace-pre-wrap font-serif text-2xs text-ink-2">
                  {m.proposed[0].content.slice(0, 400)}{m.proposed[0].content.length > 400 ? "…" : ""}
                </div>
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
            )}
          </div>
        ))}

        {/* 撤销记录 */}
        {reverts.length > 0 && (
          <div className="mt-3 border-t border-line pt-2">
            <div className="mb-1 text-2xs font-medium text-ink-3">可撤销的改动</div>
            {reverts.map((r) => (
              <div key={r.id} className="mb-1 flex items-center gap-2 text-2xs text-ink-2">
                <span className="min-w-0 flex-1 truncate" title={r.target_path}>{r.target_path}</span>
                <button onClick={() => void undo(r.id)} className="shrink-0 rounded px-1.5 py-0.5 text-danger hover:bg-danger/10">撤销</button>
              </div>
            ))}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* 输入区 */}
      <div className="shrink-0 border-t border-line p-2.5">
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
    </aside>
  );
}
