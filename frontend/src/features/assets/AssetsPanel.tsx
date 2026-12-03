import { useMemo, useState } from "react";
import { IconChevronDown, IconMore } from "@/components/icons";
import type { Asset } from "@/api/types";
import { ASSET_KINDS, kindLabel } from "@/features/assets/assetTypes";

/**
 * 设定面板（照马良「设定」tab 实测，2026-11-30）
 *
 * 结构：
 *   筛选行：`设定 1 · 角色 0 · 悬念 0` + 图标按钮
 *   按马良 9 大类分组折叠：
 *     角色 / 地点 / 物品 / 背景知识（8 子类）/ 组织·势力 / 事件 / 概念·规则 / 生物·种族 / 魔法体系
 *   每条：名称 + 类型徽标 + ⋮
 *
 * 与「目录」的区别：设定是资料，不是写作流。
 */
export function AssetsPanel({
  assets,
  counts,
  activeId,
  onSelect,
}: {
  assets: Asset[];
  counts: Record<string, number>;
  activeId?: string | null;
  onSelect: (a: Asset) => void;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [q, setQ] = useState("");
  // 马良实测：筛选行是 3 个可切换 checked 按钮（不是静态文字）；另有紧凑视图开关
  const [filter, setFilter] = useState<{ setting: boolean; character: boolean; suspense: boolean }>({
    setting: true, character: true, suspense: true,
  });
  const [compact, setCompact] = useState(false);

  const byKind = useMemo(() => {
    const m: Record<string, Asset[]> = {};
    // 筛选行：按类型开关过滤（马良 3 个 checked 按钮的真实语义）
    const kindVisible = (kind: string): boolean => {
      if (kind === "character") return filter.character;
      if (kind === "suspense") return filter.suspense;
      return filter.setting; // 其余都归"设定"
    };
    for (const a of assets) {
      if (q.trim() && !a.name.includes(q.trim())) continue;
      if (!kindVisible(a.kind)) continue;
      (m[a.kind] ??= []).push(a);
    }
    return m;
  }, [assets, q, filter]);

  const toggle = (k: string) => setOpen((o) => ({ ...o, [k]: !o[k] }));

  // 统计：设定(非角色非悬念) / 角色 / 悬念
  const charCount = counts.character ?? 0;
  const suspCount = counts.suspense ?? 0;
  const settingCount = Object.entries(counts)
    .filter(([k]) => k !== "character" && k !== "suspense")
    .reduce((s, [, v]) => s + v, 0);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 筛选行（马良实测：3 个可切换 checked 按钮 + 帮助/多选/紧凑视图） */}
      <div className="flex shrink-0 items-center gap-1 px-3 pb-2">
        {([
          ["setting", "设定", settingCount],
          ["character", "角色", charCount],
          ["suspense", "悬念", suspCount],
        ] as const).map(([key, label, count]) => (
          <button
            key={key}
            onClick={() => setFilter((f) => ({ ...f, [key]: !f[key] }))}
            title={`筛选${label}`}
            data-on={filter[key]}
            className="rounded px-1.5 py-0.5 text-2xs"
            style={
              filter[key]
                ? { background: "rgb(220 232 224)", color: "rgb(52 84 71)" }
                : { color: "rgb(108 109 114)" }
            }
          >
            {label} {count}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-0.5">
          <button className="tool-btn" title="资料区怎么用">?</button>
          <button className="tool-btn" title="多选模式">☑</button>
          <button
            className="tool-btn"
            title="切换为紧凑视图"
            data-on={compact}
            style={compact ? { background: "rgb(220 232 224)", color: "rgb(52 84 71)" } : undefined}
            onClick={() => setCompact((v) => !v)}
          >
            ◫
          </button>
        </div>
      </div>

      {/* 搜索 */}
      <div className="shrink-0 px-3 pb-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索设定..."
          className="w-full rounded-md bg-input px-3 py-1.5 text-sm text-ink outline-none placeholder:text-ink-3 focus:ring-1 focus:ring-accent/40"
        />
      </div>

      {/* 9 大类分组 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-1 pb-4">
        {ASSET_KINDS.map((k) => {
          const list = byKind[k.key] ?? [];
          // 背景知识有子类：把子类也翻出来
          const childLists = (k.children ?? []).map((c) => ({
            key: c.key,
            label: c.label,
            list: byKind[c.key] ?? [],
          }));
          const childTotal = childLists.reduce((s, c) => s + c.list.length, 0);
          const total = list.length + childTotal;
          if (total === 0 && q.trim()) return null;

          const isOpen = open[k.key] ?? total > 0;

          return (
            <div key={k.key} className="mb-0.5">
              <div className="group flex items-center gap-1 px-2 py-1.5">
                <button
                  onClick={() => toggle(k.key)}
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                >
                  <IconChevronDown
                    size={12}
                    className={"text-ink-3 transition-transform " + (isOpen ? "" : "-rotate-90")}
                  />
                  <span className="text-[13px] font-medium" style={{ color: "rgb(51 52 56)" }}>
                    {k.label}
                  </span>
                  <span className="text-2xs text-ink-3">{total}</span>
                </button>
                <button className="tool-btn shrink-0 opacity-0 group-hover:opacity-100" title="操作">
                  <IconMore size={12} />
                </button>
              </div>

              {isOpen && (
                <div className="pb-1">
                  {/* 大类自身的条目 */}
                  {list.map((a) => (
                    <AssetRow
                      key={a.id}
                      asset={a}
                      active={activeId === a.id}
                      onClick={() => onSelect(a)}
                      compact={compact}
                    />
                  ))}
                  {/* 子类 */}
                  {childLists.map((c) =>
                    c.list.length === 0 ? null : (
                      <div key={c.key}>
                        <p className="px-2 py-1 pl-6 text-2xs text-ink-3">
                          {c.label} {c.list.length}
                        </p>
                        {c.list.map((a) => (
                          <AssetRow
                            key={a.id}
                            asset={a}
                            active={activeId === a.id}
                            onClick={() => onSelect(a)}
                            indent
                            compact={compact}
                          />
                        ))}
                      </div>
                    ),
                  )}
                  {total === 0 && <p className="px-2 py-1 pl-6 text-2xs text-ink-3">暂无</p>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AssetRow({
  asset,
  active,
  onClick,
  indent,
  compact,
}: {
  asset: Asset;
  active: boolean;
  onClick: () => void;
  indent?: boolean;
  compact?: boolean;
}) {
  return (
    <div className={"group flex items-center gap-1.5 pr-2 " + (indent ? "pl-9" : "pl-6")}>
      <button
        onClick={onClick}
        className={
          "flex min-w-0 flex-1 items-center gap-2 text-left " + (compact ? "py-0" : "py-1") + (active ? " row-active" : "")
        }
        style={{ color: "rgb(51 52 56)" }}
      >
        <span className="min-w-0 flex-1 truncate text-xs">{asset.name}</span>
        <span className="shrink-0 text-2xs" style={{ color: "rgb(108 109 114)" }}>
          {kindLabel(asset.kind)}
        </span>
      </button>
      <button className="tool-btn shrink-0 opacity-0 group-hover:opacity-100" title="操作">
        <IconMore size={11} />
      </button>
    </div>
  );
}
