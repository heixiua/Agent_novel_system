import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { Book, User } from "@/api/types";
import { ImportPanel } from "@/features/books/ImportPanel";

type TrashItem = { slug: string; name: string; genre: string; deleted_at: string | null; bytes: number };

export function BooksPage({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [books, setBooks] = useState<Book[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [genre, setGenre] = useState("");
  // 审查 P2（#13）：空书名点创建原来毫无反馈
  const [formErr, setFormErr] = useState("");
  // 审查 P2（#6）：删除 + 回收站
  const [confirmDel, setConfirmDel] = useState("");
  const [trashOpen, setTrashOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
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

  async function create(e: React.FormEvent) {
    e.preventDefault();
    const n = name.trim();
    if (!n) {
      setFormErr("书名不能为空（也不能只输空格）");
      return;
    }
    setFormErr("");
    try {
      await api.createBook(n, genre.trim());
      setName("");
      setGenre("");
      setCreating(false);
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
    <div className="books-shell mx-auto h-full max-w-[1180px] overflow-auto px-8 py-10">
      <header className="mb-10 flex items-baseline justify-between">
        <div className="flex items-center gap-3">
          <span className="brand-seal" aria-hidden>墨</span>
          <div>
            <h1 className="font-serif text-2xl font-semibold tracking-wide">墨案</h1>
            <p className="text-sm text-ink-3">
              {user.display_name || user.username} · 小说列表
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              setTrashOpen((v) => !v);
              if (!trashOpen) void loadTrash();
            }}
            className="btn-ghost px-3 py-1.5 text-sm"
          >
            回收站{trash.length ? `（${trash.length}）` : ""}
          </button>
          <Link to="/tasks" className="btn-ghost px-3 py-1.5 text-sm">
            运行记录
          </Link>
          <button onClick={onLogout} className="btn-ghost px-3 py-1.5 text-sm">
            退出
          </button>
        </div>
      </header>

      <div className="mb-6 flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">我的小说</h2>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setImportOpen(true)}
            className="btn-ghost px-4 py-2 text-sm"
          >
            导入旧稿
          </button>
          <button
            onClick={() => setCreating((v) => !v)}
            className="btn-primary px-4 py-2 text-sm"
          >
            {creating ? "取消" : "新建小说"}
          </button>
        </div>
      </div>

      {importOpen && (
        <ImportPanel
          onClose={() => setImportOpen(false)}
          onImported={() => {
            setImportOpen(false);
            void load();
          }}
        />
      )}

      {creating && (
        <form
          onSubmit={create}
          className="surface-card mb-8 p-5"
          noValidate
        >
          <p className="ph-emboss mb-3 text-[13px]">新建小说</p>
          <label className="mb-1 block text-sm text-ink-2" htmlFor="bname">
            小说标题
          </label>
          <input
            id="bname"
            value={name}
            onChange={(e) => { setName(e.target.value); if (formErr) setFormErr(""); }}
            placeholder="给作品起个名字"
            className="mb-1 w-full rounded-md border border-line bg-bg px-3 py-2 text-base outline-none focus:border-accent"
          />
          {formErr && <p className="mb-2 text-xs text-danger" role="alert">{formErr}</p>}
          <label className="mb-1 mt-2 block text-sm text-ink-2" htmlFor="bgenre">
            题材（可选）
          </label>
          <input
            id="bgenre"
            value={genre}
            onChange={(e) => setGenre(e.target.value)}
            placeholder="如 历史穿越 / 武侠"
            className="mb-4 w-full rounded-md border border-line bg-bg px-3 py-2 text-base outline-none focus:border-accent"
          />
          <button type="submit" className="btn-primary px-5 py-2 text-sm">
            创建
          </button>
        </form>
      )}

      {err && (
        <p className="mb-4 text-sm text-danger" role="alert">
          {err}
        </p>
      )}

      {loading ? (
        <p className="text-ink-3">加载中…</p>
      ) : books.length === 0 ? (
        <p className="empty-plate px-6 py-10 text-ink-3">还没有小说。点「新建小说」开始。</p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {books.map((b) => (
            <li key={b.id} className="group relative">
              <Link
                to={`/books/${b.id}`}
                className="book-card ph-lift block px-5 py-4"
              >
                <div className="flex gap-3">
                  <span className="book-spine mt-1 self-stretch" aria-hidden />
                  <div className="min-w-0">
                    <p className="pr-8 font-serif text-lg font-semibold">{b.name}</p>
                    <p className="mt-1 text-sm text-ink-3">
                      {b.genre || "未设题材"} · {b.phase}
                    </p>
                  </div>
                </div>
              </Link>
              {confirmDel === b.id ? (
                <div className="absolute right-3 top-3 flex items-center gap-1 rounded bg-paper/95 px-1 py-0.5 shadow">
                  <span className="text-2xs text-danger">确认删除？</span>
                  <button
                    disabled={busy === b.id}
                    onClick={(e) => { e.preventDefault(); void remove(b); }}
                    className="rounded px-1.5 py-0.5 text-2xs text-danger hover:bg-danger/10 disabled:opacity-50"
                  >
                    删除
                  </button>
                  <button
                    onClick={(e) => { e.preventDefault(); setConfirmDel(""); }}
                    className="rounded px-1.5 py-0.5 text-2xs text-ink-3 hover:bg-line/60"
                  >
                    取消
                  </button>
                </div>
              ) : (
                <button
                  onClick={(e) => { e.preventDefault(); setConfirmDel(b.id); }}
                  title="删除（可在回收站恢复）"
                  className="absolute right-3 top-3 rounded px-1.5 py-0.5 text-2xs text-ink-3 opacity-0 transition-opacity hover:bg-line/60 hover:text-danger group-hover:opacity-100"
                >
                  删除
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {trashOpen && (
        <section className="mt-10 border-t border-line pt-6">
          <h2 className="mb-3 text-lg font-semibold">回收站</h2>
          {trash.length === 0 ? (
            <p className="text-sm text-ink-3">回收站是空的。删掉的书会先放这里，随时可以恢复。</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {trash.map((t) => (
                <li key={t.slug} className="flex items-center gap-3 rounded-md bg-white px-4 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{t.name}</p>
                    <p className="text-2xs text-ink-3">
                      {t.genre || "未设题材"} · 删除于 {t.deleted_at ? t.deleted_at.replace("T", " ").slice(0, 16) : "未知"} ·{" "}
                      {(t.bytes / 1024).toFixed(0)} KB
                    </p>
                  </div>
                  <button
                    disabled={busy === t.slug}
                    onClick={() => void restore(t.slug)}
                    className="ml-auto shrink-0 rounded border border-line px-3 py-1 text-xs text-ink-2 hover:bg-line/50 disabled:opacity-50"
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
  );
}
