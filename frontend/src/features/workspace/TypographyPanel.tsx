import { useState } from "react";
import {
  DEFAULT_PREFS,
  FONTS,
  readPrefs,
  writePrefs,
  type Prefs,
  type SavePrefs,
  type Typo,
  type ViewPrefs,
} from "@/features/workspace/editorPrefs";

/**
 * 编辑器设置面板（P1：马良 9 分类里的「编辑器设置」那一页）。
 *
 * 三组：排版 / 显示 / 保存。全部落到 editorPrefs 的单一真源，
 * 改完立刻生效（CSS 变量 + 底栏条件渲染 + 自动保存定时器读的就是这份）。
 */

function Row({ label, value, children }: { label: string; value?: string; children: React.ReactNode }) {
  return (
    <label className="flex items-center gap-3 py-1.5">
      <span className="w-[70px] shrink-0 text-xs text-ink-2">{label}</span>
      <span className="flex-1">{children}</span>
      {value !== undefined && <span className="w-[56px] shrink-0 text-right text-2xs text-ink-3">{value}</span>}
    </label>
  );
}

function Range({
  label,
  value,
  min,
  max,
  step,
  suffix,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  suffix: (v: number) => string;
  onChange: (v: number) => void;
}) {
  return (
    <Row label={label} value={suffix(value)}>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-[rgb(52,84,71)]"
        aria-label={label}
      />
    </Row>
  );
}

function Switch({
  label,
  on,
  onChange,
  hint,
}: {
  label: string;
  on: boolean;
  onChange: (v: boolean) => void;
  hint?: string;
}) {
  return (
    <div className="flex items-start gap-3 py-1.5">
      <span className="w-[70px] shrink-0 pt-0.5 text-xs text-ink-2">{label}</span>
      <span className="flex-1">
        <button
          role="switch"
          aria-checked={on}
          aria-label={label}
          onClick={() => onChange(!on)}
          className="inline-flex h-[20px] w-[34px] items-center rounded-full border transition-colors"
          style={{
            background: on ? "rgb(var(--accent))" : "rgb(var(--line))",
            borderColor: on ? "rgb(var(--accent))" : "rgb(var(--line))",
          }}
        >
          <span
            className="ml-[2px] inline-block h-[14px] w-[14px] rounded-full bg-paper transition-transform"
            style={{ transform: on ? "translateX(14px)" : "none" }}
          />
        </button>
        {hint && <span className="pl-2 text-2xs text-ink-3">{hint}</span>}
      </span>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="pt-1">
      <p className="pb-0.5 text-2xs font-medium" style={{ color: "rgb(108 109 114)" }}>
        {title}
      </p>
      {children}
    </section>
  );
}

export function TypographyPanel({ onClose }: { onClose: () => void }) {
  const [p, setP] = useState<Prefs>(() => readPrefs());

  function patchTypo(patch: Partial<Typo>) {
    const next = { ...p, typo: { ...p.typo, ...patch } };
    setP(next);
    writePrefs(next);
  }
  function patchView(patch: Partial<ViewPrefs>) {
    const next = { ...p, view: { ...p.view, ...patch } };
    setP(next);
    writePrefs(next);
  }
  function patchSave(patch: Partial<SavePrefs>) {
    const next = { ...p, save: { ...p.save, ...patch } };
    setP(next);
    writePrefs(next);
  }

  const t = p.typo;

  return (
    <>
      <div className="fixed inset-0 z-[68]" onClick={onClose} />
      <div
        className="fixed right-4 top-[64px] z-[70] w-[340px] rounded-lg border border-line bg-paper p-3 shadow-xl"
        role="dialog"
        aria-label="编辑器设置"
      >
        <div className="flex items-center pb-1">
          <h3 className="font-serif text-[14px] font-semibold text-ink">编辑器设置</h3>
          <button
            className="ml-auto rounded px-1.5 text-xs text-ink-3 hover:text-ink"
            onClick={() => {
              setP(DEFAULT_PREFS);
              writePrefs(DEFAULT_PREFS);
            }}
          >
            恢复默认
          </button>
          <button className="ml-2 text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        <div className="max-h-[70vh] overflow-y-auto pr-0.5">
          <Group title="排版">
            <Row label="字体">
              <select
                value={t.font}
                onChange={(e) => patchTypo({ font: e.target.value })}
                className="w-full rounded border border-line bg-input px-2 py-1 text-xs text-ink"
                aria-label="字体"
              >
                {FONTS.map((f) => (
                  <option key={f.key} value={f.key}>
                    {f.label}
                  </option>
                ))}
              </select>
            </Row>
            <Row label="字重">
              <select
                value={t.weight}
                onChange={(e) => patchTypo({ weight: Number(e.target.value) })}
                className="w-full rounded border border-line bg-input px-2 py-1 text-xs text-ink"
                aria-label="字重"
              >
                <option value={400}>正常 400</option>
                <option value={500}>中黑 500</option>
                <option value={600}>加粗 600</option>
              </select>
            </Row>
            <Range
              label="字号"
              value={t.size}
              min={0}
              max={28}
              step={1}
              suffix={(v) => (v > 0 ? `${v}px` : "自适应")}
              onChange={(v) => patchTypo({ size: v })}
            />
            <Range
              label="行间距"
              value={t.line}
              min={1.4}
              max={2.6}
              step={0.1}
              suffix={(v) => `${v.toFixed(1)}x`}
              onChange={(v) => patchTypo({ line: v })}
            />
            <Range
              label="字符间距"
              value={t.letter}
              min={-0.5}
              max={3}
              step={0.5}
              suffix={(v) => (v === 0 ? "标准" : `${v}px`)}
              onChange={(v) => patchTypo({ letter: v })}
            />
            <Range
              label="段落间距"
              value={t.para}
              min={0}
              max={40}
              step={2}
              suffix={(v) => `${v}px`}
              onChange={(v) => patchTypo({ para: v })}
            />
            <Range
              label="缩进大小"
              value={t.indent}
              min={0}
              max={3}
              step={0.5}
              suffix={(v) => `${v}em`}
              onChange={(v) => patchTypo({ indent: v })}
            />
            <Range
              label="最大行宽"
              value={t.cap}
              min={0}
              max={1800}
              step={100}
              suffix={(v) => (v > 0 ? `${v}px` : "铺满")}
              onChange={(v) => patchTypo({ cap: v })}
            />
            <Range
              label="水平边距"
              value={t.padH}
              min={0}
              max={160}
              step={4}
              suffix={(v) => (v > 0 ? `${v}px` : "默认")}
              onChange={(v) => patchTypo({ padH: v })}
            />
            <Range
              label="垂直边距"
              value={t.padV}
              min={0}
              max={64}
              step={2}
              suffix={(v) => `${v}px`}
              onChange={(v) => patchTypo({ padV: v })}
            />
          </Group>

          <Group title="显示">
            <Switch label="底部状态栏" on={p.view.showBottom} onChange={(v) => patchView({ showBottom: v })} />
            <Switch label="显示字数" on={p.view.showWords} onChange={(v) => patchView({ showWords: v })} />
            <Switch
              label="超字数提醒"
              on={p.view.showWordTip}
              onChange={(v) => patchView({ showWordTip: v })}
              hint="超过 3000 字时的提示条"
            />
          </Group>

          <Group title="保存">
            <Switch
              label="自动保存"
              on={p.save.auto}
              onChange={(v) => patchSave({ auto: v })}
              hint="正文改过才计时"
            />
            <Row label="保存间隔">
              <select
                value={p.save.minutes}
                onChange={(e) => patchSave({ minutes: Number(e.target.value) })}
                disabled={!p.save.auto}
                className="w-full rounded border border-line bg-input px-2 py-1 text-xs text-ink disabled:opacity-50"
                aria-label="保存间隔"
              >
                <option value={1}>1 分钟</option>
                <option value={3}>3 分钟</option>
                <option value={5}>5 分钟</option>
                <option value={10}>10 分钟</option>
              </select>
            </Row>
            <p className="pt-0.5 text-2xs text-ink-3">
              自动保存仍走乐观锁：文件被别人改过会提示冲突，不会静默覆盖。
            </p>
          </Group>

          <p className="pt-2 text-2xs text-ink-3">
            默认铺满中间栏、字号跟随屏幕。行号 / 当前行高亮 / Vim 模式我方编辑器不支持，不摆。
          </p>
        </div>
      </div>
    </>
  );
}
