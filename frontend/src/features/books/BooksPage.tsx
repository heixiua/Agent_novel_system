import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { Book, User } from "@/api/types";

export function BooksPage({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [books, setBooks] = useState<Book[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [genre, setGenre] = useState("");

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
    if (!name.trim()) return;
    try {
      await api.createBook(name.trim(), genre.trim());
      setName("");
      setGenre("");
      setCreating(false);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "创建失败");
    }
  }

  return (
    <div className="mx-auto h-full max-w-[960px] overflow-auto px-8 py-10">
      <header className="mb-10 flex items-baseline justify-between">
        <div>
          <h1 className="font-serif text-2xl font-semibold tracking-wide">墨案</h1>
          <p className="text-sm text-ink-3">
            {user.display_name || user.username} · 小说列表
          </p>
        </div>
        <div className="flex items-center gap-4">
          <Link to="/tasks" className="text-sm text-ink-3 hover:text-ink">
            运行记录
          </Link>
          <button onClick={onLogout} className="text-sm text-ink-3 hover:text-ink">
            退出
          </button>
        </div>
      </header>

      <div className="mb-6 flex items-center justify-between">
        <h2 className="text-lg font-semibold">我的小说</h2>
        <button
          onClick={() => setCreating((v) => !v)}
          className="rounded-md bg-ink px-4 py-2 text-sm text-white hover:opacity-90"
        >
          {creating ? "取消" : "新建小说"}
        </button>
      </div>

      {creating && (
        <form onSubmit={create} className="mb-8 rounded-lg bg-left p-5">
          <label className="mb-1 block text-sm text-ink-2" htmlFor="bname">
            小说标题
          </label>
          <input
            id="bname"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="给作品起个名字"
            className="mb-4 w-full rounded-md border border-line bg-bg px-3 py-2 text-base outline-none focus:border-accent"
          />
          <label className="mb-1 block text-sm text-ink-2" htmlFor="bgenre">
            题材（可选）
          </label>
          <input
            id="bgenre"
            value={genre}
            onChange={(e) => setGenre(e.target.value)}
            placeholder="如 历史穿越 / 武侠"
            className="mb-4 w-full rounded-md border border-line bg-bg px-3 py-2 text-base outline-none focus:border-accent"
          />
          <button type="submit" className="rounded-md bg-ink px-5 py-2 text-sm text-white hover:opacity-90">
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
        <p className="text-ink-3">还没有小说。点「新建小说」开始。</p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {books.map((b) => (
            <li key={b.id}>
              <Link
                to={`/books/${b.id}`}
                className="block rounded-lg bg-left px-5 py-4 transition-colors hover:bg-active"
              >
                <p className="font-serif text-lg font-semibold">{b.name}</p>
                <p className="mt-1 text-sm text-ink-3">
                  {b.genre || "未设题材"} · {b.phase}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
