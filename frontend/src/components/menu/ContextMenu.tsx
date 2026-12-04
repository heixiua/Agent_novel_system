import { useEffect, useRef, type ReactElement } from "react";

/**
 * 操作菜单（规格源：马良目录侧栏拆解.md 二/三节 + 浏览器实测）
 *
 * 实测尺寸：容器 190 宽 / 项 180×34 / fontSize 12px / padding 6px 8px
 * 容器：bg rgb(250,247,241)、radius 9px、padding 4px
 *       border 1px solid rgba(51,52,56,.14)、shadow 0 8px 24px rgba(51,52,56,.13)
 * 危险项：字色 rgb(164,67,80)
 */

export type MenuItem =
  | {
      kind: "item";
      key: string;
      label: string;
      icon?: (p: { size?: number }) => ReactElement;
      /** 右侧灰色小标注，如「工具箱」「免费」 */
      badge?: string;
      danger?: boolean;
      disabled?: boolean;
      onClick: () => void;
    }
  | { kind: "separator"; key: string };

export function ContextMenu({
  open,
  x,
  y,
  items,
  onClose,
}: {
  open: boolean;
  x: number;
  y: number;
  items: MenuItem[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDocDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const t = setTimeout(() => {
      document.addEventListener("mousedown", onDocDown);
      document.addEventListener("keydown", onKey);
    }, 0);
    return () => {
      clearTimeout(t);
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  // 越界回弹
  useEffect(() => {
    if (!open || !ref.current) return;
    const el = ref.current;
    const r = el.getBoundingClientRect();
    let nx = x;
    let ny = y;
    if (r.right > window.innerWidth - 8) nx = Math.max(8, x - 190);
    if (r.bottom > window.innerHeight - 8) ny = Math.max(8, window.innerHeight - r.height - 8);
    if (nx !== x || ny !== y) {
      el.style.left = `${nx}px`;
      el.style.top = `${ny}px`;
    }
  }, [open, x, y]);

  if (!open) return null;

  return (
    <div
      ref={ref}
      role="menu"
      style={{
        position: "fixed",
        left: x,
        top: y,
        width: 190,
        padding: 4,
        // 玻璃浮层：尺寸沿用马良实测（190/180×34/12px），材质换成半透明+背景模糊。
        // 去掉 1px 描边，改用内高光 + 外投影塑形，避免边框和阴影重叠成双层线。
        background: "rgb(252 250 244 / 0.86)",
        backdropFilter: "blur(18px) saturate(1.25)",
        WebkitBackdropFilter: "blur(18px) saturate(1.25)",
        borderRadius: 10,
        boxShadow:
          "0 16px 40px -12px rgba(58,48,34,0.30), 0 2px 6px rgba(58,48,34,0.10), inset 0 1px 0 rgba(255,255,255,0.95)",
        zIndex: 50,
      }}
    >
      {items.map((it) =>
        it.kind === "separator" ? (
          <div
            key={it.key}
            style={{ height: 1, margin: "4px 6px", background: "rgba(51,52,56,0.10)" }}
          />
        ) : (
          <button
            key={it.key}
            role="menuitem"
            disabled={it.disabled}
            onClick={() => {
              it.onClick();
              onClose();
            }}
            className="flex w-full items-center gap-2 text-left disabled:opacity-40"
            style={{
              width: 180,
              height: 34,
              padding: "6px 8px",
              fontSize: 12,
              color: it.danger ? "rgb(164,67,80)" : "rgb(51,52,56)",
              borderRadius: 6,
              background: "transparent",
            }}
            onMouseEnter={(e) => {
              if (!it.disabled) e.currentTarget.style.background = "rgba(51,52,56,0.06)";
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background = "transparent";
            }}
          >
            {it.icon && (
              <span style={{ width: 14, display: "inline-flex", justifyContent: "center", opacity: 0.75 }}>
                {it.icon({ size: 13 })}
              </span>
            )}
            <span className="flex-1 truncate">{it.label}</span>
            {it.badge && (
              <span
                className="shrink-0 rounded px-1"
                style={{ fontSize: 10, color: "rgb(122,123,128)", background: "rgba(51,52,56,0.07)" }}
              >
                {it.badge}
              </span>
            )}
          </button>
        ),
      )}
    </div>
  );
}
