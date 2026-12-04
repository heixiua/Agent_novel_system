import { useState } from "react";
import { Knob, MechNumber, PowrSwitch } from "@/components/Physical";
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
 *
 * 2026-12-04 视觉升级：排版 8 项由滑杆换成旋钮（拖上/滚轮/方向键都能调，
 * 读数走机械数字），显示与保存的开关换成通电开关。理由是这些值本身是
 * 「连续刻度」，旋钮比滑杆更符合"在调一台机器"的手感，也省纵向空间。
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

/** 字体/字重这类三选一：凹槽里三个凸起键，选中的通电下沉 */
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
      <span className="w-[70px] shrink-0 text-xs text-ink-2">{label}</span>
      <div className="ph-rail flex flex-1 gap-1 p-1" role="group" aria-label={label}>
        {options.map((o) => (
          <button
            key={o.key}
            type="button"
            aria-pressed={value === o.key}
            data-on={value === o.key}
            onClick={() => onChange(o.key)}
            className="ph-btn flex-1 py-1 text-[11px] text-ink-2"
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
    <section className="pt-1">
      <p className="ph-emboss pb-1 font-medium">{title}</p>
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
        className="ph-glass fixed right-4 top-[64px] z-[70] w-[348px] p-3"
        role="dialog"
        aria-label="编辑器设置"
      >
        <div className="flex items-center pb-1.5">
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

        <div className="max-h-[72vh] overflow-y-auto pr-0.5">
          <Group title="排版">
            <Segmented
              label="字体"
              value={t.font}
              options={FONTS.map((f) => ({
                key: f.key,
                // 分段键只放短名（衬线/楷体/黑体），全名进 title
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

            <div className="ph-rail mt-1 grid grid-cols-3 gap-y-3 px-1 py-3">
              <Knob
                label="字号"
                value={t.size}
                min={0}
                max={28}
                step={1}
                unit={t.size > 0 ? "px" : ""}
                format={(v) => (v > 0 ? String(v) : "自动")}
                // 0 = 跟随屏幕；1–11px 没有意义（会把正文缩成蚂蚁），拖到这区间直接抬到 12
                onChange={(v) => patchTypo({ size: v > 0 && v < 12 ? 12 : v })}
              />
              <Knob
                label="行间距"
                value={t.line}
                min={1.4}
                max={2.6}
                step={0.1}
                unit="x"
                format={(v) => v.toFixed(1)}
                onChange={(v) => patchTypo({ line: v })}
              />
              <Knob
                label="字符间距"
                value={t.letter}
                min={-0.5}
                max={3}
                step={0.5}
                unit={t.letter === 0 ? "" : "px"}
                format={(v) => (v === 0 ? "标准" : String(v))}
                onChange={(v) => patchTypo({ letter: v })}
              />
              <Knob
                label="段落间距"
                value={t.para}
                min={0}
                max={40}
                step={2}
                unit="px"
                onChange={(v) => patchTypo({ para: v })}
              />
              <Knob
                label="缩进"
                value={t.indent}
                min={0}
                max={3}
                step={0.5}
                unit="em"
                format={(v) => v.toFixed(1)}
                onChange={(v) => patchTypo({ indent: v })}
              />
              <Knob
                label="行宽上限"
                value={t.cap}
                min={0}
                max={1800}
                step={100}
                unit={t.cap > 0 ? "px" : ""}
                format={(v) => (v > 0 ? String(v) : "铺满")}
                onChange={(v) => patchTypo({ cap: v })}
              />
              <Knob
                label="水平边距"
                value={t.padH}
                min={0}
                max={160}
                step={4}
                unit={t.padH > 0 ? "px" : ""}
                format={(v) => (v > 0 ? String(v) : "默认")}
                onChange={(v) => patchTypo({ padH: v })}
              />
              <Knob
                label="垂直边距"
                value={t.padV}
                min={0}
                max={64}
                step={2}
                unit="px"
                onChange={(v) => patchTypo({ padV: v })}
              />
              <div className="flex flex-col items-center justify-center gap-1 text-center">
                <MechNumber value={t.size > 0 ? t.size : "自"} unit={t.size > 0 ? "px" : ""} width={2} />
                <span className="text-[10px] leading-tight text-ink-3">当前生效字号</span>
              </div>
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
            <Row label="保存间隔">
              <select
                value={p.save.minutes}
                onChange={(e) => patchSave({ minutes: Number(e.target.value) })}
                disabled={!p.save.auto}
                className="w-full rounded-md bg-input px-2 py-1 text-xs text-ink shadow-[inset_0_1px_2px_rgb(150_140_120/0.25)] disabled:opacity-50"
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
