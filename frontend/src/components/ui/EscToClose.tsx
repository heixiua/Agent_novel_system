import { useEffect } from "react";

/**
 * 给任何浮层挂 Esc 关闭。
 *
 * 2026-12-04 实测：全站浮层只有右键菜单能 Esc 关闭，Aa 排版面板 / 工具面板 /
 * 模式菜单都只能点遮罩——键盘用户被卡在浮层里。这里做成一个空组件挂进去，
 * 不改各面板原有状态管理。
 */
export function EscToClose({ onClose, when = true }: { onClose: () => void; when?: boolean }) {
  useEffect(() => {
    if (!when) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // 浮层里的输入框正在输入时也允许 Esc 退出（与桌面软件一致）
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, when]);
  return null;
}
