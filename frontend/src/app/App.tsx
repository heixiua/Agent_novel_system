import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api, getToken, setToken } from "@/api/client";
import type { User } from "@/api/types";
import { LoginPage } from "@/features/auth/LoginPage";
import { BooksPage } from "@/features/books/BooksPage";
import { TasksPage } from "@/features/tasks/TasksPage";
import { WorkspacePage } from "@/features/workspace/WorkspacePage";
import { ChangePasswordGate } from "@/features/auth/ChangePasswordGate";
import { AppDialogHost } from "@/features/ui/appDialogs";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [mustChange, setMustChange] = useState(false);
  const [pwdFile, setPwdFile] = useState("");
  const [pwdFileExists, setPwdFileExists] = useState(false);
  const navigate = useNavigate();

  // 登录后检查是否还在用默认密码（豆包审查 B/F-P1：首次启动强制改密）
  useEffect(() => {
    if (!user) { setMustChange(false); setPwdFile(""); setPwdFileExists(false); return; }
    let alive = true;
    (async () => {
      try {
        const r = await api.passwordStatus();
        if (alive) {
          setMustChange(r.must_change);
          setPwdFile(r.initial_password_file || "");
          setPwdFileExists(Boolean(r.initial_password_file_exists));
        }
      } catch {
        if (alive) setMustChange(false);
      }
    })();
    return () => { alive = false; };
  }, [user]);

  useEffect(() => {
    let alive = true;
    (async () => {
      if (!getToken()) {
        setLoading(false);
        return;
      }
      try {
        const r = await api.me(() => {
          setToken(null);
          setUser(null);
        });
        if (alive) setUser(r.user as User);
      } catch {
        if (alive) setUser(null);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  if (loading) {
    return (
      <div className="grid h-full place-items-center text-ink-3">加载中…</div>
    );
  }

  return (
    <div className="moan-ui h-full">
    <Routes>
      <Route
        path="/login"
        element={
          user ? (
            <Navigate to="/" replace />
          ) : (
            <LoginPage
              onSuccess={(u) => {
                setUser(u);
                navigate("/", { replace: true });
              }}
            />
          )
        }
      />
      <Route
        path="/"
        element={user ? <BooksPage user={user} onLogout={() => { setToken(null); setUser(null); }} /> : <Navigate to="/login" replace />}
      />
      <Route
        path="/books/:bookId"
        element={user ? <WorkspacePage user={user} /> : <Navigate to="/login" replace />}
      />
      <Route
        path="/tasks"
        element={user ? <TasksPage user={user} /> : <Navigate to="/login" replace />}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>

    <AppDialogHost />

    {user && mustChange && (
      // 改密成功才关闭；点「退出登录」则清 token 回登录页
      <ChangePasswordGate
        initialPasswordFile={pwdFile}
        initialPasswordFileExists={pwdFileExists}
        onDone={() => {
          setMustChange(false);
          // 改密后旧 token 已吊销、user 上的 must_change_password 也过期了。
          // 不刷新的话列表页会留着一条“首次使用请先修改初始密码”的红字，
          // 用户以为没改成功。这里直接重载一次，状态最干净。
          window.location.reload();
        }}
        onLogout={() => {
          // 改密门里点「退出登录」：清 token 回登录页，不再走状态重查
          setToken(null);
          setUser(null);
          navigate("/login", { replace: true });
        }}
      />
    )}
  </div>
  );
}
