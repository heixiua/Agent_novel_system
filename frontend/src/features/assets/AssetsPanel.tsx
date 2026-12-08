import { useMemo, useState } from "react";
import { IconCheck, IconChevronDown, IconDoc, IconInfo, IconList, IconMore } from "@/components/icons";
import type { Asset } from "@/api/types";
import { SearchEmpty } from "@/components/SearchEmpty";
import { ASSET_KINDS, kindLabel } from "@/features/assets/assetTypes";
import { appConfirm, appPrompt } from "@/features/ui/appDialogs";
import { suspenseStatus } from "@/features/assets/status";

/**
 * 设定面板（照旧稿「设定」tab 实测 2026-11-30 / 点击响应补抓 2026-12-04）
 *
 * 结构：
 *   筛选行：`设定 N · 角色 N · 悬念 N`（三个可切换 checked 按钮）
 *         + 右侧 `?` 资料区怎么用 / `☑` 多选模式 / `◫` 紧凑视图
 *   按 9 大类分组折叠，每条 = 打开编辑 + `⋮` 更多操作
 *   组头 `⋮` = 在该类新建设定（后端不支持的类给出原因，不做死按钮）
 *
 * 全部按钮都有真实动作：无动作的一律不渲染。
 */

/** 后端 KINDS 白名单（backend/server/routers/assets.py），不在里面的类不能手建 */
const CREATABLE = new Set([
  "setting", "character", "suspense", "outline",
  "item", "place", "org", "event", "concept",
]);

/** 搜索归一化：全角/半角冒号、空白都视为同一种分隔符（P2-3）。
 *  `设定：` / `设定:` / `设定` 都应命中同一批卡；名字里的冒号不参与匹配。
 */
export function normalizeAssetQuery(s: string): string {
  return (s || "")
    .normalize("NFKC")
    .replace(/[\s\u3000]+/g, "")
    .replace(/[：:]/g, "");
}

export function AssetsPanel({
  assets,
  counts,
  activeId,
  query,
  onQueryChange,
  onSelect,
  onCreate,
  onDelete,
  onRename,
}: {
  assets: Asset[];
  counts: Record<string, number>;
  activeId?: string | null;
  /** 搜索由左栏顶部统一控制，面板不再重复放一个输入框 */
  query: string;
  onQueryChange: (v: string) => void;
  onSelect: (a: Asset) => void;
  /** 在某个大类下新建 */
  onCreate?: (kind: string) => void;
  /** 删除（父级负责调接口 + 刷新） */
  onDelete?: (a: Asset) => void;
  /** 改名（父级负责调接口 + 刷新） */
  onRename?: (a: Asset, name: string) => void;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [filter, setFilter] = useState<{ setting: boolean; character: boolean; suspense: boolean }>({
    setting: true, character: true, suspense: true,
  });
  const [compact, setCompact] = useState(false);
  const [help, setHelp] = useState(false);
  const [multi, setMulti] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [menu, setMenu] = useState<
    | { type: "group"; kind: string; label: string; x: number; y: number }
    | { type: "asset"; asset: Asset; x: number; y: number }
    | null
  >(null);

  const byKind = useMemo(() => {
    const m: Record<string, Asset[]> = {};
    const kindVisible = (kind: string): boolean => {
      if (kind === "character") return filter.character;
      if (kind === "suspense") return filter.suspense;
      return filter.setting;
    };
    const nq = normalizeAssetQuery(query);
    for (const a of assets) {
      if (nq && !normalizeAssetQuery(a.name).includes(nq)) continue;
      if (!kindVisible(a.kind)) continue;
      (m[a.kind] ??= []).push(a);
    }
    return m;
  }, [assets, query, filter]);

  const visibleCount = useMemo(
    () => Object.values(byKind).reduce((sum, list) => sum + list.length, 0),
    [byKind],
  );

  const toggle = (k: string) => setOpen((o) => ({ ...o, [k]: !o[k] }));

  const charCount = counts.character ?? 0;
  const suspCount = counts.suspense ?? 0;
  const settingCount = Object.entries(counts)
    .filter(([k]) => k !== "character" && k !== "suspense")
    .reduce((s, [, v]) => s + v, 0);

  function openMenu(
    e: React.MouseEvent,
    payload: { type: "group"; kind: string; label: string } | { type: "asset"; asset: Asset },
  ) {
    e.stopPropagation();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setMenu({ ...payload, x: r.right, y: r.bottom + 4 } as NonNullable<typeof menu>);
  }

  function togglePick(id: string) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function exitMulti() {
    setMulti(false);
    setPicked(new Set());
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 筛选行 */}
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
            className="chip"
            aria-pressed={filter[key]}
          >
            {label} {count}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-0.5">
          <button className="tool-btn" title="资料区怎么用" aria-label="资料区怎么用" onClick={() => setHelp((v) => !v)}>
            <IconInfo size={14} />
          </button>
          <button
            className="tool-btn"
            title={multi ? "退出多选" : "多选模式"}
            data-on={multi}
            onClick={() => (multi ? exitMulti() : setMulti(true))}
            aria-label="多选模式"
          >
            <IconCheck size={14} />
          </button>
          <button
            className="tool-btn"
            title="切换为紧凑视图"
            data-on={compact}
            onClick={() => setCompact((v) => !v)}
            aria-label="紧凑视图"
          >
            <IconList size={14} />
          </button>
        </div>
      </div>

      {/* 帮助卡 */}
      {help && (
        <div
          className="mx-3 mb-2 rounded-md px-3 py-2 text-2xs leading-relaxed"
          style={{ background: "rgb(var(--well))", border: "1px solid rgb(var(--line))", color: "rgb(var(--ink-2))" }}
        >
          <p className="mb-1" style={{ color: "rgb(var(--ink))" }}>
            资料区怎么用
          </p>
          <p>· 上面三个按钮切换看设定 / 角色 / 悬念，再点一次取消该类。</p>
          <p>· 每条点正文打开编辑卡；点 ⋮ 可重命名或删除。</p>
          <p>· 组头 ⋮ 可以在该类下直接新建。背景知识子类由 canon 同步产生，不支持手建。</p>
          <p>· 角色和设定会装配进 AI 上下文，不想被看到的在卡里开「对 AI 隐藏」。</p>
          <button className="mt-1.5 text-accent" onClick={() => setHelp(false)}>
            知道了
          </button>
        </div>
      )}

      {/* 搜索由左栏顶部统一控制；这里只回结果数与空态 */}
      {query.trim() && visibleCount > 0 && (
        <div className="search-count-bar mx-3 mb-2">
          <span>
            找到 <b>{visibleCount}</b> 条
          </span>
          <button type="button" onClick={() => onQueryChange("")}>
            清除
          </button>
        </div>
      )}

      {/* 分组列表 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-1 pb-4">
        {visibleCount === 0 && query.trim() ? (
          <SearchEmpty
            query={query.trim()}
            hint="按设定名或角色名搜索，或换个更短的关键词"
            onClear={() => onQueryChange("")}
          />
        ) : (
          ASSET_KINDS.map((k) => {
          const list = byKind[k.key] ?? [];
          const childLists = (k.children ?? []).map((c) => ({
            key: c.key,
            label: c.label,
            list: byKind[c.key] ?? [],
          }));
          const childTotal = childLists.reduce((s, c) => s + c.list.length, 0);
          const total = list.length + childTotal;
          if (total === 0 && query.trim()) return null;

          const isOpen = open[k.key] ?? total > 0;

          return (
            <div key={k.key} className="mb-0.5">
              <div className="group asset-group">
                <button
                  onClick={() => toggle(k.key)}
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                >
                  <IconChevronDown
                    size={12}
                    className={"text-ink-3 transition-transform " + (isOpen ? "" : "-rotate-90")}
                  />
                  <span className="asset-group-title">{k.label}</span>
                  <span className="asset-count">{total}</span>
                </button>
                <button
                  className="tool-btn shrink-0 opacity-0 group-hover:opacity-100"
                  title="操作"
                  onClick={(e) => openMenu(e, { type: "group", kind: k.key, label: k.label })}
                >
                  <IconMore size={12} />
                </button>
              </div>

              {isOpen && (
                <div className="pb-1">
                  {list.map((a) => (
                    <AssetRow
                      key={a.id}
                      asset={a}
                      active={activeId === a.id}
                      onClick={() => (multi ? togglePick(a.id) : onSelect(a))}
                      onMenu={(e) => openMenu(e, { type: "asset", asset: a })}
                      checked={picked.has(a.id)}
                      multi={multi}
                      compact={compact}
                    />
                  ))}
                  {childLists.map((c) =>
                    c.list.length === 0 ? null : (
                      <div key={c.key}>
                        <p className="asset-subgroup">
                          {c.label} {c.list.length}
                        </p>
                        {c.list.map((a) => (
                          <AssetRow
                            key={a.id}
                            asset={a}
                            active={activeId === a.id}
                            onClick={() => (multi ? togglePick(a.id) : onSelect(a))}
                            onMenu={(e) => openMenu(e, { type: "asset", asset: a })}
                            checked={picked.has(a.id)}
                            multi={multi}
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
        }))}
      </div>

      {/* 多选操作条 */}
      {multi && (
        <div
          className="flex shrink-0 items-center gap-2 px-3 py-2 text-2xs"
          style={{ borderTop: "1px solid rgb(var(--line))", background: "rgb(var(--bg))" }}
        >
          <span className="text-ink-2">已选 {picked.size}</span>
          <button
            className="ml-auto rounded px-2 py-1 text-danger disabled:opacity-40"
            disabled={picked.size === 0 || !onDelete}
            title={onDelete ? "删除所选" : "当前不可删除"}
            onClick={async () => {
              if (!onDelete) return;
              const targets = assets.filter((a) => picked.has(a.id));
              if (!targets.length) return;
              if (!(await appConfirm(`删除 ${targets.length} 条？会移入回收目录。`, {
                title: "删除资产",
                confirmText: "删除",
                tone: "danger",
              }))) return;
              targets.forEach((a) => onDelete(a));
              setPicked(new Set());
            }}
          >
            删除所选
          </button>
          <button className="rounded px-2 py-1 text-ink-3" onClick={exitMulti}>
            退出多选
          </button>
        </div>
      )}

      {/* 浮动菜单（fixed，避开列表裁剪） */}
      {menu && (
        <>
          <div className="fixed inset-0 z-[70]" onClick={() => setMenu(null)} />
          <div
            className="ph-glass fixed z-[71] w-44 overflow-hidden rounded-md py-1"
            style={{
              left: Math.max(8, menu.x - 176),
              top: menu.y,
            }}
          >
            {menu.type === "group" ? (
              CREATABLE.has(menu.kind) ? (
                <MenuItem
                  label={`新建${menu.label}`}
                  disabled={!onCreate}
                  onClick={() => {
                    onCreate?.(menu.kind);
                    setMenu(null);
                  }}
                />
              ) : (
                <div className="px-3 py-2 text-2xs text-ink-3">
                  「{menu.label}」由 canon 同步产生，不支持手建
                </div>
              )
            ) : (
              <>
                <MenuItem
                  label="打开编辑"
                  onClick={() => {
                    onSelect(menu.asset);
                    setMenu(null);
                  }}
                />
                <MenuItem
                  label="重命名"
                  disabled={!onRename}
                  onClick={async () => {
                    const v = await appPrompt("新的名称", menu.asset.name, {
                      title: "重命名资产",
                      confirmText: "保存",
                      placeholder: "输入新名称",
                    });
                    if (v && v.trim() && v.trim() !== menu.asset.name) onRename?.(menu.asset, v.trim());
                    setMenu(null);
                  }}
                />
                <MenuItem
                  label="删除"
                  danger
                  disabled={!onDelete}
                  onClick={async () => {
                    if (await appConfirm(`删除「${menu.asset.name}」？会移入回收目录。`, {
                      title: "删除资产",
                      confirmText: "删除",
                      tone: "danger",
                    })) onDelete?.(menu.asset);
                    setMenu(null);
                  }}
                />
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function MenuItem({
  label,
  onClick,
  danger,
  disabled,
}: {
  label: string;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className="menu-item"
      data-danger={danger ? "true" : undefined}
    >
      {label}
    </button>
  );
}

function AssetRow({
  asset,
  active,
  onClick,
  onMenu,
  checked,
  multi,
  indent,
  compact,
}: {
  asset: Asset;
  active: boolean;
  onClick: () => void;
  onMenu: (e: React.MouseEvent) => void;
  checked: boolean;
  multi: boolean;
  indent?: boolean;
  compact?: boolean;
}) {
  const status = asset.kind === "suspense" ? suspenseStatus(asset.summary) : "";
  return (
    <div className={"group asset-row " + (indent ? "asset-row-indent" : "")}>
      {multi && (
        <input
          type="checkbox"
          checked={checked}
          onChange={onClick}
          className="h-3 w-3 shrink-0 accent-[rgb(52,84,71)]"
          title={`选择 ${asset.name}`}
        />
      )}
      <button
        onClick={onClick}
        className={
          "asset-row-main " + (compact ? "is-compact " : "") + (active ? "row-active" : "")
        }
      >
        <span className="asset-row-name">{asset.name}</span>
        {status ? (
          <span className="asset-row-status" title={status}>
            {status}
          </span>
        ) : (
          <span className="asset-row-kind">{kindLabel(asset.kind)}</span>
        )}
      </button>
      <button
        className="tool-btn shrink-0 opacity-0 group-hover:opacity-100"
        title="操作"
        onClick={onMenu}
      >
        <IconMore size={11} />
      </button>
      {/* 只有角色行有「生成角色分享图」（旧稿 28×28）。我方没有图像生成能力：
          按 DoD 做成 disabled + 明确理由，不做点了没反应的假按钮。 */}
      {asset.kind === "character" && (
        <button
          className="tool-btn shrink-0 opacity-40"
          title="生成角色分享图：当前未接入图像生成，接入后可按角色出分享图"
          aria-label="生成角色分享图（暂未接入）"
          disabled
        >
          <IconDoc size={11} />
        </button>
      )}
    </div>
  );
}
