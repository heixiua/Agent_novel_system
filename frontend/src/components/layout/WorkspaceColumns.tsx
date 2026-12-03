import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  type CSSProperties,
  type HTMLAttributes,
} from "react";
import "./workspaceColumns.css";

export type ColumnSpec = {
  /** 初始宽度（px 或 css 值） */
  initial: string;
  /** 最小宽度（px） */
  min: number;
  /** 折叠时轨道为 0 */
  collapsed?: boolean;
  label: string;
};

type Side = "left" | "right";

interface Props extends HTMLAttributes<HTMLDivElement> {
  /** localStorage 键前缀，区分不同布局 */
  layoutId: string;
  left?: ColumnSpec;
  right?: ColumnSpec;
  /** 中间列最小宽度 */
  minCenter?: number;
  gap?: number;
}

const SIDES: Side[] = ["left", "right"];

/**
 * 三栏可拖拽布局。
 * 设计要点（照 AI-Novel 实现）：
 * - 轨道宽度由 CSS 变量 clamp 计算，组件只注入变量
 * - 分隔条绝对定位，不占 grid 轨道
 * - 拖拽写入 --{side}-preferred，松手存 localStorage
 * - 分隔条是 button，支持键盘左右方向键调整（ARIA slider 语义）
 */
export function WorkspaceColumns({
  layoutId,
  left,
  right,
  minCenter = 360,
  gap = 0,
  className = "",
  children,
  ...rest
}: Props) {
  const sides = useMemo(() => ({ left, right }) as Record<Side, ColumnSpec | undefined>, [left, right]);

  const style = useMemo(() => {
    const s: Record<string, string> = {
      "--workspace-center-min": `${minCenter}px`,
      "--workspace-gap": `${gap}px`,
      "--workspace-tracks": [
        left ? "var(--left-track)" : null,
        "minmax(0, 1fr)",
        right ? "var(--right-track)" : null,
      ]
        .filter(Boolean)
        .join(" "),
    };
    for (const side of SIDES) {
      const col = sides[side];
      s[`--${side}-default`] = col?.initial ?? "0px";
      s[`--${side}-min`] = `${col?.min ?? 0}px`;
      s[`--${side}-gap`] = col ? "var(--workspace-gap)" : "0px";
      if (!col || col.collapsed) s[`--${side}-track`] = col?.initial ?? "0px";
    }
    return s as CSSProperties;
  }, [left, right, minCenter, gap, sides]);

  return (
    <div {...rest} className={`workspace-columns ${className}`} style={{ ...style, ...rest.style }}>
      {children}
      {left && !left.collapsed && (
        <ColumnDivider side="left" column={left} layoutId={layoutId} minCenter={minCenter} />
      )}
      {right && !right.collapsed && (
        <ColumnDivider side="right" column={right} layoutId={layoutId} minCenter={minCenter} />
      )}
    </div>
  );
}

function ColumnDivider({
  side,
  column,
  layoutId,
  minCenter,
}: {
  side: Side;
  column: ColumnSpec;
  layoutId: string;
  minCenter: number;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const drag = useRef<{ startX: number; startWidth: number } | null>(null);
  const panelId = useId();
  const storageKey = `workspace-width:${layoutId}:${side}`;
  const variable = `--${side}-preferred`;

  /** 读实际轨道宽度 */
  const readWidth = useCallback((): number => {
    const el = ref.current;
    if (!el?.parentElement) return 0;
    const tracks = getComputedStyle(el.parentElement).gridTemplateColumns.split(/\s+/).map(parseFloat);
    const idx = side === "left" ? 0 : tracks.length - 1;
    return tracks[idx] ?? 0;
  }, [side]);

  const apply = useCallback(
    (px: number) => {
      const el = ref.current;
      if (!el?.parentElement) return;
      const tracks = getComputedStyle(el.parentElement).gridTemplateColumns.split(/\s+/).map(parseFloat);
      const idx = side === "left" ? 0 : tracks.length - 1;
      const neighbor = tracks[side === "left" ? 1 : tracks.length - 2] ?? 0;
      const max = Math.max(column.min, (tracks[idx] ?? 0) + neighbor - minCenter);
      const next = Math.round(Math.max(column.min, Math.min(max, px)));
      el.parentElement.style.setProperty(variable, `${next}px`);
      el.setAttribute("aria-valuenow", String(next));
      el.setAttribute("aria-valuemax", String(Math.round(max)));
      el.setAttribute("aria-valuetext", `${next} 像素`);
    },
    [column.min, minCenter, side, variable],
  );

  // 恢复上次宽度
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el?.parentElement) return;
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved && /^\d+px$/.test(saved)) el.parentElement.style.setProperty(variable, saved);
    } catch {
      /* 存不了就用默认宽度 */
    }
    const w = readWidth();
    el.setAttribute("aria-valuenow", String(Math.round(w)));
    el.setAttribute("aria-valuetext", `${Math.round(w)} 像素`);
  }, [readWidth, storageKey, variable]);

  // 拖拽
  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const onMove = (e: PointerEvent) => {
      if (!drag.current) return;
      const delta = e.clientX - drag.current.startX;
      apply(drag.current.startWidth + (side === "left" ? delta : -delta));
    };
    const onUp = () => {
      if (!drag.current) return;
      drag.current = null;
      document.body.style.cursor = "";
      const value = el.parentElement?.style.getPropertyValue(variable) ?? "";
      try {
        if (value) localStorage.setItem(storageKey, value);
        else localStorage.removeItem(storageKey);
      } catch {
        /* 忽略存储失败 */
      }
    };

    el.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [apply, side, storageKey, variable]);

  const onPointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    e.preventDefault();
    ref.current?.setPointerCapture?.(e.pointerId);
    drag.current = { startX: e.clientX, startWidth: readWidth() };
    document.body.style.cursor = "col-resize";
  };

  // 键盘可调（无障碍）
  const onKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    const step = e.shiftKey ? 40 : 10;
    const cur = readWidth();
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      apply(cur + (side === "left" ? -step : step));
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      apply(cur + (side === "left" ? step : -step));
    } else if (e.key === "Home") {
      e.preventDefault();
      apply(column.min);
    }
  };

  return (
    <button
      ref={ref}
      type="button"
      data-column-divider={side}
      role="separator"
      aria-orientation="vertical"
      aria-label={`调整${column.label}宽度`}
      aria-controls={panelId}
      aria-valuemin={column.min}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
    />
  );
}
