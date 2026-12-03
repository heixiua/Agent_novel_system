import { Link } from "react-router-dom";
import type { User } from "@/api/types";
import { TasksPanel } from "./TasksPanel";

export function TasksPage({ user }: { user: User }) {
  return (
    <div className="flex h-full flex-col">
      <header className="flex h-14 shrink-0 items-center gap-4 px-5">
        <Link to="/" className="text-sm text-ink-3 hover:text-ink">
          ← 书架
        </Link>
        <span className="font-serif text-lg font-semibold">运行记录</span>
        <span className="text-xs text-ink-3">{user.display_name || user.username}</span>
      </header>
      <main className="min-h-0 flex-1">
        <TasksPanel />
      </main>
    </div>
  );
}
