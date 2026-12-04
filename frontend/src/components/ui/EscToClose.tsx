import { useEffect } from "react";

/**
 * 给任何浮层挂 Esc 关闭。
 *
 * 2026-12-04 实测：全站浮层只有右键菜单能 Esc 关闭，Aa 排版面板 / 工具面板 /
 * 模式菜单都只能点遮罩——键盘用户被卡在浮层里。这里做成一个空组件挂进去，
 * 不改各面板原有状态管理。
 *
 * 2026-12-04 二轮修：卡内小窗（.card-pop）自己处理 Esc。若外层卡片也监听，
 * 一次 Esc 会把「卡片 + 小窗」一起关掉。约定：只要栈顶还有小窗/菜单，外层让路。
 */
export function EscToClose({
  onClose,
  when = true,
  selfSelector,
}: {
  onClose: () => void;
  when?: boolean;
  /** 浮层根节点选择器；顶层就是自己时允许 Esc 关闭，避免把自己也挡掉 */
  selfSelector?: string;
}) {
  useEffect(() => {
    if (!when) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const top = document.querySelector<HTMLElement>(".card-pop, .menu-pop, .ctx-menu");
      if (top && !(selfSelector && top.matches(selfSelector))) return;
      // 浮层里的输入框正在输入时也允许 Esc 退出（与桌面软件一致）
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, when, selfSelector]);
  return null;
}
