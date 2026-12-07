/**
 * 物理感控件：旋钮、通电开关、机械数字、抽拉卡片、玻璃按钮。
 *
 * 设计立场（2026-12-04）：
 * - 底座取纸底同族色，靠「亮面/暗面双向阴影」塑形，不用 border+shadow 双层描边。
 * - 旋钮的读数与刻度是同一份状态的两种呈现，拖拽/滚轮/键盘都改同一个 value。
 * - 开关只做二元状态，开启时亮指示灯（强调色只出现在这里）。
 * - 所有控件都保留原生可聚焦语义：button / role=slider，键盘可用。
 */
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";

/* ---------------- 通电开关 ---------------- */

export function PowrSwitch({
  on,
  onChange,
  label,
  hint,
  disabled,
}: {
  on: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hint?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      title={hint || label}
      disabled={disabled}
      data-on={on}
      className="ph-pwr group w-full justify-between rounded-lg px-2 py-1.5 text-left text-xs transition-colors hover:bg-black/[0.025] disabled:opacity-50"
      onClick={() => onChange(!on)}
    >
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-[rgb(51,52,56)]">{label}</span>
        {hint ? <span className="mt-0.5 truncate text-[10px] text-[rgb(140,140,146)]">{hint}</span> : null}
      </span>
      <span className="flex shrink-0 items-center gap-2">
        <span className="ph-pwr-led" aria-hidden />
        <span className="ph-pwr-track">
          <span className="ph-pwr-knob" />
        </span>
      </span>
    </button>
  );
}

/* ---------------- 机械数字 ---------------- */

export function MechNumber({
  value,
  unit,
  width = 3,
  roll = true,
}: {
  value: number | string;
  unit?: string;
  width?: number;
  /** 连续拖拽的旋钮读数关掉滚轮，避免数字追不上指针 */
  roll?: boolean;
}) {
  const text = typeof value === "number" ? String(Math.round(value * 100) / 100) : value;
  const [shown, setShown] = useState(text);
  const [tick, setTick] = useState(0);
  const prev = useRef(text);

  useEffect(() => {
    if (prev.current === text) return;
    prev.current = text;
    setShown(text);
    setTick((v) => v + 1);
  }, [text]);

  const animate = roll && tick > 0;
  const chars = Array.from(shown);
  return (
    <span
      className="ph-mech inline-flex items-baseline gap-1 text-[12px]"
      aria-label={unit ? `${text} ${unit}` : text}
    >
      <span
        className="mech-roll"
        style={{ minWidth: `${width}ch` }}
        aria-hidden="true"
      >
        {chars.map((ch, i) => {
          const digit = /\d/.test(ch);
          return (
            <span
              key={`${tick}-${i}-${ch}`}
              className={digit && animate ? "mech-roll-digit" : "mech-roll-sep"}
              style={digit && animate ? ({ "--i": i } as CSSProperties) : undefined}
            >
              {ch}
            </span>
          );
        })}
      </span>
      {unit ? <span className="text-[10px] text-[rgb(120,120,126)]" aria-hidden="true">{unit}</span> : null}
    </span>
  );
}

/* ---------------- 旋钮 ---------------- */

const SWEEP = 270; // 可用角度

export function Knob({
  value,
  min,
  max,
  step = 1,
  label,
  unit = "",
  size = 58,
  onChange,
  format,
  showLabel = true,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  label: string;
  unit?: string;
  size?: number;
  onChange: (v: number) => void;
  format?: (v: number) => string;
  /** 面板里改成「旋钮 + 右侧标签」横排时置 false，避免标签重复 */
  showLabel?: boolean;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{ y: number; v: number } | null>(null);
  const [active, setActive] = useState(false);

  const clamp = useCallback(
    (v: number) => {
      const snapped = Math.round(v / step) * step;
      return Math.min(max, Math.max(min, Number(snapped.toFixed(4))));
    },
    [min, max, step],
  );

  const ratio = max === min ? 0 : (value - min) / (max - min);
  const angle = -SWEEP / 2 + ratio * SWEEP;

  const onPointerDown = (e: React.PointerEvent) => {
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
    drag.current = { y: e.clientY, v: value };
    setActive(true);
  };
  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag.current) return;
    const dy = drag.current.y - e.clientY; // 上拖增大
    const span = max - min;
    onChange(clamp(drag.current.v + (dy / 120) * span));
  };
  const endDrag = () => {
    drag.current = null;
    setActive(false);
  };

  const onWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    onChange(clamp(value + (e.deltaY < 0 ? step : -step)));
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowUp" || e.key === "ArrowRight") {
      e.preventDefault();
      onChange(clamp(value + step));
    } else if (e.key === "ArrowDown" || e.key === "ArrowLeft") {
      e.preventDefault();
      onChange(clamp(value - step));
    } else if (e.key === "Home") {
      e.preventDefault();
      onChange(min);
    } else if (e.key === "End") {
      e.preventDefault();
      onChange(max);
    }
  };

  const r = size / 2 - 6;
  const c = size / 2;
  const arc = (startDeg: number, endDeg: number) => {
    const rad = (d: number) => ((d - 90) * Math.PI) / 180;
    const x1 = c + r * Math.cos(rad(startDeg));
    const y1 = c + r * Math.sin(rad(startDeg));
    const x2 = c + r * Math.cos(rad(endDeg));
    const y2 = c + r * Math.sin(rad(endDeg));
    const large = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
    return `M ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2}`;
  };
  const start = -SWEEP / 2;
  const end = start + ratio * SWEEP;

  return (
    <div className={showLabel ? "flex flex-col items-center gap-1" : "flex items-center"}>
      <div
        ref={ref}
        role="slider"
        tabIndex={0}
        aria-label={label}
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={value}
        aria-valuetext={`${format ? format(value) : value}${unit}`}
        title={`${label}：拖动上下调，滚轮微调，方向键精确调`}
        className="ph-knob relative"
        style={{ width: size, height: size }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onWheel={onWheel}
        onKeyDown={onKey}
      >
        <svg width={size} height={size} className="pointer-events-none absolute inset-0">
          {/* 刻度圈 */}
          {Array.from({ length: 21 }).map((_, i) => {
            const a = -SWEEP / 2 + (i / 20) * SWEEP;
            const rad = ((a - 90) * Math.PI) / 180;
            const r1 = r - 4;
            const r2 = r - (i % 5 === 0 ? 8 : 6);
            return (
              <line
                key={i}
                x1={c + r1 * Math.cos(rad)}
                y1={c + r1 * Math.sin(rad)}
                x2={c + r2 * Math.cos(rad)}
                y2={c + r2 * Math.sin(rad)}
                stroke="rgb(150 141 122 / 0.75)"
                strokeWidth={i % 5 === 0 ? 1.4 : 0.8}
                strokeLinecap="round"
              />
            );
          })}
          {/* 底弧 */}
          <path d={arc(start, start + SWEEP)} fill="none" stroke="rgb(190 181 163 / 0.55)" strokeWidth="2" strokeLinecap="round" />
          {/* 进度弧 */}
          {ratio > 0.001 ? (
            <path d={arc(start, end)} fill="none" stroke="rgb(var(--accent-2))" strokeWidth="2.4" strokeLinecap="round" />
          ) : null}
          {/* 指针 */}
          <line
            x1={c}
            y1={c}
            x2={c + (r - 9) * Math.cos(((angle - 90) * Math.PI) / 180)}
            y2={c + (r - 9) * Math.sin(((angle - 90) * Math.PI) / 180)}
            stroke="rgb(var(--accent))"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
          <circle cx={c} cy={c} r="3.2" fill="rgb(70 99 86 / 0.85)" />
        </svg>
      </div>
      {showLabel && (
        <div className="flex items-center gap-1">
          <span className={`text-[10px] ${active ? "text-[rgb(52,84,71)]" : "text-[rgb(120,120,126)]"}`}>{label}</span>
          <MechNumber value={format ? format(value) : value} unit={unit} width={2} roll={false} />
        </div>
      )}
    </div>
  );
}

/* ---------------- 抽拉卡片 ---------------- */

export function DrawerCard({
  open,
  onToggle,
  head,
  children,
  className = "",
}: {
  open: boolean;
  onToggle: () => void;
  head: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`doc-drawer ${className}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="doc-drawer-head"
      >
        <span className="min-w-0 flex-1">{head}</span>
        <span aria-hidden className="doc-caret" data-open={open} />
      </button>
      <div className="doc-drawer-body" data-open={open}>
        <div>
          <div>{children}</div>
        </div>
      </div>
    </div>
  );
}

/* ---------------- 玻璃按钮 ---------------- */

export function GlassButton({
  children,
  onClick,
  title,
  on,
  disabled,
  className = "",
}: {
  children: React.ReactNode;
  onClick?: () => void;
  title?: string;
  on?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      disabled={disabled}
      data-on={on}
      className={`ph-btn px-2.5 py-1 text-xs text-[rgb(72,73,78)] ${className}`}
    >
      {children}
    </button>
  );
}

/* ---------------- 让旋钮在触摸屏上不被页面滚动抢走 ---------------- */

export function usePreventScrollOnKnob() {
  useEffect(() => {
    const stop = (e: TouchEvent) => {
      const t = e.target as HTMLElement;
      if (t.closest?.(".ph-knob")) e.preventDefault();
    };
    document.addEventListener("touchmove", stop, { passive: false });
    return () => document.removeEventListener("touchmove", stop);
  }, []);
}
