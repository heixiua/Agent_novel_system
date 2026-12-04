import { useState } from "react";
import { api, setToken } from "@/api/client";
import type { User } from "@/api/types";

export function LoginPage({ onSuccess }: { onSuccess: (u: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const r = await api.login(username.trim(), password);
      setToken(r.access_token);
      onSuccess(r.user as User);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid h-full place-items-center px-6">
      <form onSubmit={submit} className="w-full max-w-[340px]">
        <h1 className="mb-1 font-serif text-2xl font-semibold tracking-wide">墨案</h1>
        <p className="mb-8 text-sm text-ink-3">小说创作工作台</p>

        <label className="mb-1 block text-sm text-ink-2" htmlFor="username">
          用户名
        </label>
        <input
          id="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          className="mb-4 w-full rounded-md border border-line bg-sidebar px-3 py-2 text-base outline-none focus:border-accent"
        />

        <label className="mb-1 block text-sm text-ink-2" htmlFor="password">
          密码
        </label>
        <input
          id="password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          className="mb-5 w-full rounded-md border border-line bg-sidebar px-3 py-2 text-base outline-none focus:border-accent"
        />

        {err && (
          <p className="mb-4 text-sm text-danger" role="alert">
            {err}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-ink px-4 py-2.5 text-base text-white transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {busy ? "登录中…" : "登录"}
        </button>

        {/* 安全（豆包审查 F-P1）：不再在登录页暴露默认账号，避免任何人开箱即用 */}
      </form>
    </div>
  );
}
