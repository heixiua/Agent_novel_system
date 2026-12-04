import { useState } from "react";
import { api } from "@/api/client";
import { IconLock } from "@/components/icons";

/**
 * 首次启动强制改密（豆包审查 B/F-P1）。
 *
 * 首次启动的密码是随机生成的，写在数据目录的「首次登录密码.txt」；
 * 不能预填 admin，也不能再暗示「出厂密码固定是 admin」来误导用户。
 *
 * 外壳与全站弹层同语法：.veil → .dlg.dlg-form → .dlg-head / .dlg-body / .dlg-foot，
 * 不另起一套居中卡片样式。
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
    <div className="veil veil-solid" role="dialog" aria-modal="true" aria-labelledby="chpw-title">
      <div className="dlg dlg-form chpw-dlg">
        <div className="dlg-head">
          <IconLock size={15} />
          <h2 id="chpw-title" className="dlg-title">请先修改初始密码</h2>
          <span className="dlg-sub">首次启动</span>
        </div>

        <div className="dlg-body">
          <p className="dlg-lead">
            首次启动的初始密码是随机生成的，不是 admin。新装用户请查看数据目录的
            「首次登录密码.txt」；老库账号请直接输入此前使用的当前密码。
            任何人拿到这台机器都能直接登录你的书稿。
          </p>

          {initialPasswordFile && initialPasswordFileExists ? (
            <p className="code-well chpw-path">
              初始密码文件：{initialPasswordFile}
            </p>
          ) : (
            <p className="code-well chpw-path">
              未找到「首次登录密码.txt」（老库账号可能没有这份文件），请直接输入你此前使用的当前密码。
            </p>
          )}

          <div className="chpw-fields">
            <label className="field-label" htmlFor="chpw-old">当前密码</label>
            <input id="chpw-old" type="password" value={oldPw} autoComplete="current-password"
              onChange={(e) => setOldPw(e.target.value)}
              placeholder="首次登录密码.txt 里的初始密码"
              className="field" />

            <label className="field-label" htmlFor="chpw-new">新密码（至少 6 位，不能是 admin）</label>
            <input id="chpw-new" type="password" value={newPw} autoComplete="new-password"
              onChange={(e) => setNewPw(e.target.value)}
              className="field" />

            <label className="field-label" htmlFor="chpw-confirm">再输一次</label>
            <input id="chpw-confirm" type="password" value={confirmPw} autoComplete="new-password"
              onChange={(e) => setConfirmPw(e.target.value)}
              className="field" />
          </div>

          {err && <p className="dlg-err" role="alert">{err}</p>}

          <p className="dlg-note">
            未修改密码前，除登录与改密外的接口都会被服务端拒绝（403）。
          </p>
        </div>

        <div className="dlg-foot">
          <span className="dlg-foot-note">改完自动进入书架</span>
          <button onClick={onLogout} disabled={busy} className="btn-ghost">退出登录</button>
          <button onClick={() => void submit()} disabled={busy} className="btn-primary">
            {busy ? "保存中…" : "修改密码"}
          </button>
        </div>
      </div>
    </div>
  );
}
