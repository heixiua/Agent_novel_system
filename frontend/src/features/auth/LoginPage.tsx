import { useState } from "react";
import { api, setToken } from "@/api/client";
import type { User } from "@/api/types";

/**
 * 登录页（2026-12-04 视觉重构）
 *
 * 结构没动：账号 / 密码 / 登录 / 错误提示 / 不暴露默认账号。
 * 变化的是构图——从"一张 340px 表单悬在空白里"变成"一本摊开的书"：
 * 左页是书封（书脊 + 书名 + 版权行 + 印章），右页是登录卡。
 * 窄屏（<900）收成单列，书封缩成页眉，表单仍是第一屏可见。
 */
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
    <div className="login-shell">
      {/* 左页：书封 */}
      <section className="login-cover" aria-hidden>
        <div className="login-book">
          <span className="login-book-spine" />
          <div className="login-book-face">
            <p className="login-kicker">MO AN · 小说创作系统</p>
            <h1 className="login-title">墨案</h1>
            <p className="login-sub">纸感编辑部 · 一座能落盘的写作工作台</p>
            <span className="login-rule" />
            <dl className="login-facts">
              <div>
                <dt>书库</dt>
                <dd>文件即真源，章节可 git</dd>
              </div>
              <div>
                <dt>引擎</dt>
                <dd>本地判据，离线可用</dd>
              </div>
              <div>
                <dt>结构</dt>
                <dd>章纲 · 设定 · 档案 · 检测</dd>
              </div>
            </dl>
            <span className="login-seal">墨案</span>
            <span className="login-folio">第一版 · 内部</span>
          </div>
        </div>
      </section>

      {/* 右页：登录卡 */}
      <section className="login-panel">
        <form onSubmit={submit} className="login-card" noValidate>
          <header className="login-card-head">
            <p className="ph-emboss">登录</p>
            <h2 className="login-card-title">回到你的书桌</h2>
            <p className="login-card-sub">账号只保存在本机，不上传。</p>
          </header>

          <label className="login-label" htmlFor="username">
            用户名
          </label>
          <input
            id="username"
            value={username}
            onChange={(e) => {
              setUsername(e.target.value);
              if (err) setErr("");
            }}
            autoComplete="username"
            autoFocus
            spellCheck={false}
            placeholder="输入用户名"
          />

          <label className="login-label" htmlFor="password">
            密码
          </label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
              if (err) setErr("");
            }}
            autoComplete="current-password"
            placeholder="输入密码"
          />

          {err && (
            <p className="login-error" role="alert">
              {err}
            </p>
          )}

          <button type="submit" disabled={busy} className="btn-primary login-submit">
            {busy ? "正在登录…" : "登录"}
          </button>

          <p className="login-foot">
            首次启动的初始密码写在数据目录的「首次登录密码.txt」，登录后会要求立即修改。
          </p>
        </form>
      </section>
    </div>
  );
}
