import { Link } from "react-router-dom";
import type { User } from "@/api/types";
import { IconChevronDown } from "@/components/icons";
import { TasksPanel } from "./TasksPanel";

/**
 * 运行记录页（2026-12-04 视觉重构）
 * 原来只有一行 14px 的「← 书架 运行记录 用户名」，页面没有报头也没有边界。
 */
export function TasksPage({ user }: { user: User }) {
  return (
    <div className="books-shell h-full overflow-auto">
      <div className="mx-auto w-full max-w-[1240px] px-6 pb-24 pt-6 sm:px-10">
        <header className="masthead">
          <div className="flex min-w-0 items-center gap-3">
            <Link to="/" className="tool-btn rotate-90" title="回到书架" aria-label="回到书架">
              <IconChevronDown size={18} />
            </Link>
            <div className="min-w-0">
              <h1 className="masthead-title">运行记录</h1>
              <p className="masthead-sub">
                {user.display_name || user.username} · 生成任务与步骤
              </p>
            </div>
          </div>
          <Link to="/" className="btn-ghost">
            回到书架
          </Link>
        </header>

        <main className="mt-6">
          <TasksPanel />
        </main>
      </div>
    </div>
  );
}
