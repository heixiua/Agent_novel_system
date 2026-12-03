import { useState } from "react";
import { api } from "@/api/client";

/**
 * 首次启动强制改密（豆包审查 B/F-P1）。
 *
 * 首次启动的密码是随机生成的，写在数据目录的「首次登录密码.txt」；
 * 不能预填 admin，也不能再暗示「出厂密码固定是 admin」来误导用户。
 */
export function ChangePasswordGate({ onDone, onLogout, initialPasswordFile = "",
  initialPasswordFileExists = false }:
  { onDone: () => void; onLogout: () => void;
    initialPasswordFile?: string; initialPasswordFileExists?: boolean }) {
  const [oldPw, setOldPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function submit() {
    setErr("");
    if (newPw !== confirmPw) { setErr("两次输入的新密码不一致"); return; }
    if (newPw.length < 6) { setErr("新密码至少 6 位"); return; }
    if (newPw.toLowerCase() === "admin") { setErr("不能继续使用默认密码 admin"); return; }
    setBusy(true);
    try {
      await api.changePassword(oldPw, newPw);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "改密失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[100] grid place-items-center" style={{ background: "rgb(0 0 0 / 0.35)" }}>
      <div className="w-[min(420px,92vw)] rounded-lg border border-line bg-bg p-5 shadow-lg">
        <h2 className="text-base font-semibold text-ink">请先修改初始密码</h2>
        <p className="mt-1 text-xs leading-relaxed text-ink-3">
          首次启动的初始密码是随机生成的，不是 admin。新装用户请查看数据目录的
          「首次登录密码.txt」；老库账号请直接输入此前使用的当前密码。
          任何人拿到这台机器都能直接登录你的书稿。
        </p>
        {initialPasswordFile && initialPasswordFileExists ? (
          <p className="mt-1 rounded border border-line bg-white px-2 py-1 text-[10px] leading-relaxed text-ink-2 break-all">
            初始密码文件：{initialPasswordFile}
          </p>
        ) : (
          <p className="mt-1 rounded border border-line bg-white px-2 py-1 text-[10px] leading-relaxed text-ink-2">
            未找到「首次登录密码.txt」（老库账号可能没有这份文件），请直接输入你此前使用的当前密码。
          </p>
        )}

        <div className="mt-4 space-y-2">
          <label className="block text-xs text-ink-2">
            当前密码
            <input type="password" value={oldPw} onChange={(e) => setOldPw(e.target.value)}
              placeholder="首次登录密码.txt 里的初始密码"
              className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink" />
          </label>
          <label className="block text-xs text-ink-2">
            新密码（至少 6 位，不能是 admin）
            <input type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)}
              className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink" />
          </label>
          <label className="block text-xs text-ink-2">
            再输一次
            <input type="password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)}
              className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink" />
          </label>
        </div>

        {err && <p className="mt-2 text-xs" style={{ color: "rgb(180 60 50)" }}>{err}</p>}

        <div className="mt-4 flex items-center justify-end gap-2">
          <button onClick={onLogout} disabled={busy}
            className="rounded px-3 py-1.5 text-xs text-ink-3 hover:bg-line/60">
            退出登录
          </button>
          <button onClick={() => void submit()} disabled={busy}
            className="rounded-md px-4 py-1.5 text-xs text-white disabled:opacity-40"
            style={{ background: "rgb(52 84 71)" }}>
            {busy ? "保存中…" : "修改密码"}
          </button>
        </div>
        <p className="mt-2 text-[10px] leading-relaxed text-ink-3">
          未修改密码前，除登录与改密外的接口都会被服务端拒绝（403）。
        </p>
      </div>
    </div>
  );
}
