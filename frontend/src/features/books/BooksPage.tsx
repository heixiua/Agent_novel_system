import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import type { Book, User } from "@/api/types";
import { ImportPanel } from "@/features/books/ImportPanel";
import { OneClickPanel } from "@/features/books/OneClickPanel";
import { STYLE_PRESETS } from "@/features/books/stylePresets";
import { SettingsPanel } from "@/features/workspace/SettingsPanel";
import { IconClose, IconGear, IconPlus, IconTrash } from "@/components/icons";

type TrashItem = { slug: string; name: string; genre: string; deleted_at: string | null; bytes: number };

/** 阶段名：后端存的是英文枚举，界面上给人看 */
const PHASE_LABEL: Record<string, string> = {
  drafting: "起草中",
  outlining: "搭纲中",
  revising: "修订中",
  done: "已完结",
};

function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  // 内测 P2-03：后端存的是 UTC，旧数据序列化后没有 Z/偏移。
  // JS 会把「2026-12-05T08:00:00」当本地时间，于是刚建的书显示「8 小时前」。
  // 没有时区标记的一律按 UTC 解析（后端新数据已带 +00:00）。
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
  const t = new Date(hasTz ? iso : `${iso}Z`);
  if (Number.isNaN(t.getTime())) return iso.slice(0, 16).replace("T", " ");
  const diff = Date.now() - t.getTime();
  const day = 86400000;
  if (diff < 0) return "刚刚";
  if (diff < 60000) return "刚刚";
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / 3600000)} 小时前`;
  if (diff < day * 7) return `${Math.floor(diff / day)} 天前`;
  return `${t.getMonth() + 1} 月 ${t.getDate()} 日`;
}

/**
 * 书架（2026-12-04 视觉重构）
 *
 * 结构没动：列出书 → 点进工作台 / 新建 / 导入旧稿 / 回收站 / 运行记录 / 退出。
 * 变化：报头 + 书库网格（书卡有厚度、书脊、题材与阶段标签、最近编辑），
 * 新建表单从「横贯全屏的一条输入框」收成 520px 的弹层。
 */
export function BooksPage({ user, onLogout, hideLogout = false }: { user: User; onLogout: () => void; hideLogout?: boolean }) {
  const navigate = useNavigate();
  const [books, setBooks] = useState<Book[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [genre, setGenre] = useState("");
  const [style, setStyle] = useState("");
  const [targetWords, setTargetWords] = useState("");
  const [formErr, setFormErr] = useState("");
  const [confirmDel, setConfirmDel] = useState("");
  const [trashOpen, setTrashOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [oneClickOpen, setOneClickOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [trash, setTrash] = useState<TrashItem[]>([]);
  const [busy, setBusy] = useState("");

  async function load() {
    setLoading(true);
    try {
      const r = await api.listBooks();
      setBooks(r.books);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  // 新建弹层：Esc 关闭
  useEffect(() => {
    if (!creating) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setCreating(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [creating]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    const n = name.trim();
    if (!n) {
      setFormErr("书名不能为空（也不能只输空格）");
      return;
    }
    setFormErr("");
    // 目标总字数：空=未设(0)；非数字按 0；负数前端先拦一道，后端 ge=0 兜底
    let target = 0;
    const tw = targetWords.trim();
    if (tw) {
      const parsed = Number(tw);
      if (!Number.isFinite(parsed) || parsed < 0) {
        setFormErr("目标总字数必须是不小于 0 的整数（留空表示不设）");
        return;
      }
      target = Math.floor(parsed);
    }
    try {
      const r = await api.createBook(n, genre.trim(), style.trim(), target);
      setName("");
      setGenre("");
      setStyle("");
      setTargetWords("");
      setCreating(false);
      // 内测 P2-05：按钮写「创建并进入」，就真的进工作台（原来是停在书架）。
      if (r.book?.id) {
        navigate(`/books/${r.book.id}`);
        return;
      }
      await load();
    } catch (e) {
      setFormErr(e instanceof Error ? e.message : "创建失败");
    }
  }

  async function remove(b: Book) {
    setBusy(b.id);
    try {
      await api.deleteBook(b.id);
      setConfirmDel("");
      setErr("");
      await load();
      if (trashOpen) await loadTrash();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "删除失败");
    } finally {
      setBusy("");
    }
  }

  async function loadTrash() {
    try {
      const r = await api.listTrash();
      setTrash(r.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "读取回收站失败");
    }
  }

  async function restore(slug: string) {
    setBusy(slug);
    try {
      await api.restoreTrash(slug);
      await loadTrash();
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "恢复失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="books-shell books-page h-full overflow-auto">
      <div className="mx-auto w-full max-w-[1560px] px-6 pb-24 pt-6 sm:px-10">
        {/* 报头：印章 + 刊名 + 用户；右侧是资料级动作 */}
        <header className="masthead">
          <div className="flex min-w-0 items-center gap-3">
            <span className="brand-seal" aria-hidden>
              墨
            </span>
            <div className="min-w-0">
              <h1 className="masthead-title">墨案</h1>
              <p className="masthead-sub">
                {user.display_name || user.username} · 书库工作台
              </p>
            </div>
          </div>
          <nav className="flex items-center gap-1.5">
            <button
              onClick={() => setSettingsOpen(true)}
              className="btn-ghost"
              title="配置模型与写作参数（新用户先在这里添加 API）"
            >
              <IconGear size={15} />
              设置
            </button>
            <button
              onClick={() => {
                setTrashOpen((v) => !v);
                if (!trashOpen) void loadTrash();
              }}
              className="btn-ghost"
              data-on={trashOpen}
            >
              回收站{trash.length ? `（${trash.length}）` : ""}
            </button>
            <Link to="/tasks" className="btn-ghost">
              运行记录
            </Link>
{!hideLogout && <button onClick={onLogout} className="btn-quiet">
  退出
</button>}
          </nav>
        </header>

        {/* 书库标题行 */}
        <div className="books-bar">
          <div className="flex items-baseline gap-2.5">
            <h2 className="books-bar-title">我的小说</h2>
            <span className="books-count mono-num">
              {loading ? "…" : `${books.length} 本`}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={() => setImportOpen(true)} className="btn-ghost">
              导入旧稿
            </button>
            <button onClick={() => setCreating(true)} className="btn-ghost">
              <IconPlus size={15} />
              新建小说
            </button>
            <button onClick={() => setOneClickOpen(true)} className="btn-primary">
              <IconPlus size={15} />
              一键开书
            </button>
          </div>
        </div>

        {err && (
          <p className="mb-4 rounded-[7px] bg-[rgb(246_232_233)] px-3 py-2 text-sm text-danger" role="alert">
            {err}
          </p>
        )}

        {loading ? (
          <div aria-busy="true">
            <p className="sr-only" role="status">正在读目录…</p>
            <ul className="books-grid">
              {Array.from({ length: 3 }).map((_, i) => (
                <li key={i}>
                  <div className="book-card book-tile book-skeleton" aria-hidden="true">
                    <span className="book-spine self-stretch" />
                    <div className="book-skeleton-col">
                      <span className="skeleton-block skel-overline" />
                      <span className="skeleton-block skel-title" />
                      <span className="skeleton-block skel-chip" />
                      <span className="skeleton-block skel-meta" />
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : books.length === 0 ? (
          <div className="empty-plate flex flex-col items-center justify-center px-8 py-20 text-center">
            <p className="empty-kicker">空书库</p>
            <p className="mt-2 font-serif text-xl text-ink">还没有书。第一本从一个名字开始。</p>
            <p className="mt-2 max-w-[36em] text-sm leading-relaxed text-ink-3">
              第一次用，先点右上角「设置」选模型或填自己的 API Key；配好再开书。
              建好后会得到 chapters / outlines / canon 三个目录：正文、章纲、设定各归各的，
              全部是可读可改的 Markdown 文件。
            </p>
            <button onClick={() => setCreating(true)} className="btn-primary mt-6">
              新建第一本
            </button>
          </div>
        ) : (
          <ul className="books-grid">
            {books.map((b) => (
              <li key={b.id} className="group relative">
                <Link to={`/books/${b.id}`} className="book-card book-tile">
                  <span className="book-spine self-stretch" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <p className="book-overline">{b.genre || "未设题材"}</p>
                    <p className="book-title">{b.name}</p>
                    <div className="book-tags">
                      <span className="chip">{PHASE_LABEL[b.phase] || b.phase || "起草中"}</span>
                    </div>
                    <p className="book-meta">
                      最近编辑 <b className="mono-num">{when(b.updated_at)}</b>
                    </p>
                  </div>
                </Link>

                {confirmDel === b.id ? (
                  <div className="absolute right-3 top-3 flex items-center gap-1 rounded-[7px] bg-paper px-1.5 py-1 shadow-[var(--sh-float)]">
                    <span className="px-1 text-2xs text-danger">确认删除？</span>
                    <button
                      disabled={busy === b.id}
                      onClick={(e) => {
                        e.preventDefault();
                        void remove(b);
                      }}
                      className="rounded px-1.5 py-0.5 text-2xs font-medium text-danger hover:bg-danger/10 disabled:opacity-50"
                    >
                      删除
                    </button>
                    <button
                      onClick={(e) => {
                        e.preventDefault();
                        setConfirmDel("");
                      }}
                      className="rounded px-1.5 py-0.5 text-2xs text-ink-3 hover:bg-line/60"
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={(e) => {
                      e.preventDefault();
                      setConfirmDel(b.id);
                    }}
                    title="删除（可在回收站恢复）"
                    aria-label={`删除《${b.name}》`}
                    className="tool-btn absolute right-3 top-3 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
                  >
                    <IconTrash size={14} />
                  </button>
                )}
              </li>
            ))}
            {/* 空位留一个「新建」格：书少时右侧不至于整片空白，也是一个真入口 */}
            <li>
              <button onClick={() => setCreating(true)} className="book-tile book-tile-new">
                <span className="book-new-plus" aria-hidden>
                  <IconPlus size={18} />
                </span>
                <span className="min-w-0">
                  <span className="book-overline">继续写</span>
                  <span className="book-title block">新建一本</span>
                  <span className="book-meta block">标题 · 题材，建好即可开写</span>
                </span>
              </button>
            </li>
          </ul>
        )}

        {/* 回收站 */}
        {trashOpen && (
          <section className="mt-12">
            <div className="books-bar">
              <h2 className="books-bar-title">回收站</h2>
              <button className="btn-quiet" onClick={() => setTrashOpen(false)}>
                收起
              </button>
            </div>
            {trash.length === 0 ? (
              <p className="empty-plate px-6 py-8 text-center text-sm text-ink-3">
                回收站是空的。删掉的书会先放这里，随时可以恢复。
              </p>
            ) : (
              <ul className="flex flex-col gap-2">
                {trash.map((t) => (
                  <li key={t.slug} className="list-row">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-serif text-base font-medium">{t.name}</p>
                      <p className="text-2xs text-ink-3">
                        {t.genre || "未设题材"} · 删除于{" "}
                        {t.deleted_at ? t.deleted_at.replace("T", " ").slice(0, 16) : "未知"} ·{" "}
                        {(t.bytes / 1024).toFixed(0)} KB
                      </p>
                    </div>
                    <button
                      disabled={busy === t.slug}
                      onClick={() => void restore(t.slug)}
                      className="btn-ghost shrink-0"
                    >
                      恢复
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
      </div>

      {/* 版权页：把页面收住，别让书架下面空成一张白纸 */}
      <footer className="books-colophon">
        <span className="books-colophon-mark">墨案</span>
        <span>本地优先 · 书稿以 Markdown 存在本机</span>
        <span className="books-colophon-sep" aria-hidden />
        <span>暖米白纸面 · 衬线正文 · 墨绿点校</span>
      </footer>

      {/* 新建小说：520px 弹层（原来是横贯全屏的一条表单） */}
      {creating && (
        <div className="scrim z-50 grid place-items-center p-4" onClick={() => setCreating(false)}>
          <form
            onSubmit={create}
            onClick={(e) => e.stopPropagation()}
            className="dlg flex w-[min(520px,100%)] flex-col"
            role="dialog"
            aria-label="新建小说"
            noValidate
          >
            <div className="dlg-head">
              <h3 className="dlg-title">新建小说</h3>
              <span className="dlg-sub">建好即可开写，目录自动生成</span>
              <button
                type="button"
                className="tool-btn ml-auto"
                onClick={() => setCreating(false)}
                aria-label="关闭"
              >
                <IconClose size={15} />
              </button>
            </div>

            <div className="dlg-body">
              <label className="field-label" htmlFor="bname">
                小说标题
              </label>
              <input
                id="bname"
                value={name}
                autoFocus
                onChange={(e) => {
                  setName(e.target.value);
                  if (formErr) setFormErr("");
                }}
                placeholder="给作品起个名字"
                className="w-full"
              />
              {formErr && (
                <p className="mt-2 text-xs text-danger" role="alert">
                  {formErr}
                </p>
              )}

              <label className="field-label mt-4" htmlFor="bgenre">
                题材（可选）
              </label>
              <input
                id="bgenre"
                value={genre}
                onChange={(e) => setGenre(e.target.value)}
                placeholder="如 历史穿越 / 武侠 / 都市"
                className="w-full"
              />

              <label className="field-label mt-4" htmlFor="bstyle">
                风格（可选，也可点下方模板）
              </label>
              <input
                id="bstyle"
                value={style}
                onChange={(e) => setStyle(e.target.value)}
                placeholder="如 冷峻悬疑 / 轻松日常 / 厚重史诗"
                className="w-full"
              />
              <div className="mt-2 flex flex-wrap gap-1.5">
                {STYLE_PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setStyle(p.name)}
                    title={p.summary}
                    className={`rounded-full border px-2.5 py-1 text-2xs transition-colors ${
                      style === p.name
                        ? "border-accent bg-accent/10 text-accent"
                        : "border-line bg-paper-2 text-ink-2 hover:border-ink-3"
                    }`}
                  >
                    {p.name}
                  </button>
                ))}
              </div>

              <label className="field-label mt-4" htmlFor="btarget">
                目标总字数（可选）
              </label>
              <input
                id="btarget"
                value={targetWords}
                inputMode="numeric"
                onChange={(e) => setTargetWords(e.target.value)}
                placeholder="如 300000（第一本建议 30 万）"
                className="w-full"
              />
              <p className="mt-3 text-2xs leading-relaxed text-ink-3">
                题材只影响默认标签与提示词，不限制写法。风格模板会写成 bible/风格范式.md，逐条注入正文生成。
              </p>
            </div>

            <div className="dlg-foot">
              <button type="button" className="btn-quiet" onClick={() => setCreating(false)}>
                取消
              </button>
              <button type="submit" className="btn-primary">
                创建并进入
              </button>
            </div>
          </form>
        </div>
      )}

      {importOpen && (
        <ImportPanel
          onClose={() => setImportOpen(false)}
          onImported={() => {
            setImportOpen(false);
            void load();
          }}
        />
      )}

      {oneClickOpen && (
        <OneClickPanel
          onClose={() => setOneClickOpen(false)}
          onCreated={(bookId) => navigate(`/books/${bookId}`)}
        />
      )}

      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} />}
    </div>
  );
}
