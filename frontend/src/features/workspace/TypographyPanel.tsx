import { useState } from "react";
import { IconClose } from "@/components/icons";
import { Knob, MechNumber, PowrSwitch } from "@/components/Physical";
import { EscToClose } from "@/components/ui/EscToClose";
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
 * 编辑器设置面板（马良 9 分类里的「编辑器设置」）。
 *
 * 三组：排版 / 显示 / 保存。全部落到 editorPrefs 单一真源，改完立刻生效。
 *
 * 2026-12-04 二次调整（实测驱动）：
 * 1. 面板 348 → clamp(348, 21vw, 404)。348 宽塞 3 列旋钮时，
 *    「行间距 / 字符间距」的读数和标签在 2560 上互相压字（截图可见），
 *    所以 8 个旋钮改成 2 列 × 4 行，每格改成「旋钮 + 标签/读数」横排。
 * 2. 顶部标题行加 Esc 关闭；原来只能点遮罩关。
 * 3. 段落间距/缩进等的单位从标签里拆到读数里，标签只留中文。
 */

/** 一格旋钮：左边盘面，右边标签 + 机械读数（读数右对齐，不再压字） */
const KNOB_SIZE = typeof window !== "undefined" && window.innerWidth >= 2400 ? 60 : 54;

function KnobCell({
  label,
  hint,
  value,
  children,
}: {
  label: string;
  hint?: string;
  value?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-3 py-2" title={hint}>
      {children}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="text-xs leading-none text-ink-2">{label}</span>
        <span className="flex items-baseline">{value}</span>
      </div>
    </div>
  );
}

function Segmented({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { key: string; label: string }[];
  value: string;
  onChange: (k: string) => void;
}) {
  return (
    <div className="flex items-center gap-3 py-1.5">
      <span className="w-[52px] shrink-0 text-xs text-ink-2">{label}</span>
      <div className="seg flex-1" role="group" aria-label={label}>
        {options.map((o) => (
          <button
            key={o.key}
            type="button"
            aria-pressed={value === o.key}
            data-on={value === o.key}
            onClick={() => onChange(o.key)}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="pt-2">
      <p className="ph-emboss pb-0.5">{title}</p>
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
        className="ph-glass fixed right-[clamp(8px,1vw,20px)] z-[70] flex flex-col p-3.5"
        role="dialog"
        aria-label="编辑器设置"
        style={{
          width: "clamp(348px, 21vw, 404px)",
          top: "calc(var(--topbar-h) + 8px)",
          maxHeight: "calc(100dvh - var(--topbar-h) - 24px)",
        }}
      >
        <EscToClose onClose={onClose} />

        <div className="flex items-center gap-1 pb-2">
          <h3 className="dlg-title">编辑器设置</h3>
          <button
            className="btn-quiet ml-auto"
            onClick={() => {
              setP(DEFAULT_PREFS);
              writePrefs(DEFAULT_PREFS);
            }}
          >
            恢复默认
          </button>
          <button className="tool-btn" onClick={onClose} aria-label="关闭">
            <IconClose size={14} />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">
          <Group title="排版">
            <Segmented
              label="字体"
              value={t.font}
              options={FONTS.map((f) => ({
                key: f.key,
                label: f.label.split(/[（(]/)[0],
              }))}
              onChange={(k) => patchTypo({ font: k })}
            />
            <Segmented
              label="字重"
              value={String(t.weight)}
              options={[
                { key: "400", label: "正常" },
                { key: "500", label: "中黑" },
                { key: "600", label: "加粗" },
              ]}
              onChange={(k) => patchTypo({ weight: Number(k) })}
            />

            {/* 8 个旋钮：2 列 × 4 行。旋钮 54，读数在右，密度够但不压字。 */}
            <div className="ph-rail mt-2 grid grid-cols-2 gap-x-3 px-2.5 py-1">
              <KnobCell
                label="字号"
                hint="0 = 跟随屏幕；正文默认 20.75px"
                value={
                  <span className="ph-mech text-xs">
                    {t.size > 0 ? `${t.size} px` : "自动"}
                  </span>
                }
              >
                <Knob
                  label="字号"
                  value={t.size}
                  min={0}
                  max={28}
                  step={1}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ size: v > 0 && v < 12 ? 12 : v })}
                />
              </KnobCell>

              <KnobCell
                label="行间距"
                value={<span className="ph-mech text-xs">{t.line.toFixed(1)}×</span>}
              >
                <Knob
                  label="行间距"
                  value={t.line}
                  min={1.4}
                  max={2.6}
                  step={0.1}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ line: v })}
                />
              </KnobCell>

              <KnobCell
                label="字符间距"
                value={
                  <span className="ph-mech text-xs">
                    {t.letter === 0 ? "标准" : `${t.letter} px`}
                  </span>
                }
              >
                <Knob
                  label="字符间距"
                  value={t.letter}
                  min={-0.5}
                  max={3}
                  step={0.5}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ letter: v })}
                />
              </KnobCell>

              <KnobCell
                label="段落间距"
                value={<span className="ph-mech text-xs">{t.para} px</span>}
              >
                <Knob
                  label="段落间距"
                  value={t.para}
                  min={0}
                  max={40}
                  step={2}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ para: v })}
                />
              </KnobCell>

              <KnobCell label="首行缩进" value={<span className="ph-mech text-xs">{t.indent.toFixed(1)} em</span>}>
                <Knob
                  label="首行缩进"
                  value={t.indent}
                  min={0}
                  max={3}
                  step={0.5}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ indent: v })}
                />
              </KnobCell>

              <KnobCell label="行宽上限" value={<span className="ph-mech text-xs">{t.cap > 0 ? `${t.cap} px` : "铺满"}</span>}>
                <Knob
                  label="行宽上限"
                  value={t.cap}
                  min={0}
                  max={1800}
                  step={100}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ cap: v })}
                />
              </KnobCell>

              <KnobCell label="水平边距" value={<span className="ph-mech text-xs">{t.padH > 0 ? `${t.padH} px` : "默认"}</span>}>
                <Knob
                  label="水平边距"
                  value={t.padH}
                  min={0}
                  max={160}
                  step={4}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ padH: v })}
                />
              </KnobCell>

              <KnobCell label="垂直边距" value={<span className="ph-mech text-xs">{t.padV} px</span>}>
                <Knob
                  label="垂直边距"
                  value={t.padV}
                  min={0}
                  max={64}
                  step={2}
                  size={KNOB_SIZE}
                  showLabel={false}
                  onChange={(v) => patchTypo({ padV: v })}
                />
              </KnobCell>
            </div>

            {/* 生效读数：一行，别占一格旋钮 */}
            <div className="mt-1.5 flex items-center justify-between rounded-[7px] px-1 py-1">
              <span className="text-2xs text-ink-3">当前生效字号</span>
              <MechNumber value={t.size > 0 ? t.size : "自动"} unit={t.size > 0 ? "px" : ""} width={4} />
            </div>
          </Group>

          <Group title="显示">
            <PowrSwitch
              label="底部状态栏"
              on={p.view.showBottom}
              onChange={(v) => patchView({ showBottom: v })}
            />
            <PowrSwitch label="显示字数" on={p.view.showWords} onChange={(v) => patchView({ showWords: v })} />
            <PowrSwitch
              label="超字数提醒"
              hint="超过 3000 字时的提示条"
              on={p.view.showWordTip}
              onChange={(v) => patchView({ showWordTip: v })}
            />
          </Group>

          <Group title="保存">
            <PowrSwitch
              label="自动保存"
              hint="正文改过才计时"
              on={p.save.auto}
              onChange={(v) => patchSave({ auto: v })}
            />
            <div className="flex items-center gap-3 py-1.5">
              <span className="w-[52px] shrink-0 text-xs text-ink-2">间隔</span>
              <select
                value={p.save.minutes}
                onChange={(e) => patchSave({ minutes: Number(e.target.value) })}
                disabled={!p.save.auto}
                className="flex-1"
                aria-label="保存间隔"
              >
                <option value={1}>1 分钟</option>
                <option value={3}>3 分钟</option>
                <option value={5}>5 分钟</option>
                <option value={10}>10 分钟</option>
              </select>
            </div>
            <p className="pb-1 pt-0.5 text-2xs leading-relaxed text-ink-3">
              自动保存仍走乐观锁：文件被别人改过会提示冲突，不会静默覆盖。
            </p>
          </Group>

          <p className="pb-1 pt-2 text-2xs leading-relaxed text-ink-3">
            默认铺满中间栏、字号跟随屏幕。行号 / 当前行高亮 / Vim 模式我方编辑器不支持，不摆。
          </p>
        </div>
      </div>
    </>
  );
}

