import { useMemo, useState } from "react";
import { IconChevronDown, IconDoc, IconMore } from "@/components/icons";
import type { Asset, Chapter } from "@/api/types";

/**
 * 文档面板（照马良「文档」tab 实测，2026-11-30 用户截图）
 *
 * 结构：
 *   顶部统计：`10 份文档 · 4 个文件夹` + 保存态「编辑停顿2秒后自动保存」
 *   分组树（可折叠，每组右侧计数 + ⋮）：
 *     ▾ 共享文档  0     （空态「暂无文档」）
 *     ▾ 档案      3     → 正文 1 / 角色 4 / 时间线（已保存）
 *     ▾ 官方文档  4 只读
 *   每条：文件图标 + 名称 + 状态徽标（已保存 / 只读）+ ⋮
 *
 * 与「目录」的区别：目录是章节写作流（卷>章），文档是资料库（档案/时间线/官方范式）。
 */
const OFFICIAL_DOCS = [
  { name: "番茄文风", tag: "只读" },
  { name: "知乎文风", tag: "只读" },
  { name: "融合仿写小说指南", tag: "只读" },
  { name: "黄金三章", tag: "只读" },
];

export function DocsPanel({
  chapters,
  assets,
  onOpenChapter,
  onOpenDoc,
}: {
  chapters: Chapter[];
  assets: Asset[];
  onOpenChapter?: (n: number) => void;
  /** 点文档条目 → 打开档案（kind=chapter 传章号，kind=character 传角色名；label 用于多开 tab 区分） */
  onOpenDoc?: (kind: "chapter" | "character" | "timeline" | "official", target: number | string, label?: string) => void;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({
    shared: true,
    archive: true,
    body: true,
    role: true,
    official: true,
  });

  const toggle = (k: string) => setOpen((o) => ({ ...o, [k]: !o[k] }));

  // 叶子节点的 ⋮ 菜单（打开 / 复制名称）—— 组头不再挂空按钮
  const [leafMenu, setLeafMenu] = useState<
    { name: string; x: number; y: number; open?: () => void } | null
  >(null);
  const leafMenuFor = (name: string, open?: () => void) => (e: React.MouseEvent) => {
    e.stopPropagation();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setLeafMenu({ name, x: r.right, y: r.bottom + 4, open });
  };

  // 档案 → 角色（取 character 类资产）
  const roles = useMemo(() => assets.filter((a) => a.kind === "character"), [assets]);

  const folderCount = 4;
  const docCount = chapters.length + roles.length + 1 + OFFICIAL_DOCS.length;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 顶部统计 */}
      <div className="shrink-0 px-3 pb-1">
        <p className="text-2xs text-ink-3">
          {docCount} 份文档 · {folderCount} 个文件夹
        </p>
        <p className="mt-0.5 text-2xs text-ink-3">· 编辑停顿2秒后自动保存</p>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-1 pb-4">
        {/* 共享文档 */}
        <Group
          label="共享文档"
          count={0}
          open={open.shared}
          onToggle={() => toggle("shared")}
          empty="暂无文档"
        />

        {/* 档案 */}
        <Group label="档案" count={3} open={open.archive} onToggle={() => toggle("archive")}>
          {/* 正文 */}
          <SubGroup
            label="正文"
            count={chapters.length}
            open={open.body}
            onToggle={() => toggle("body")}
          >
            {chapters.map((c) => (
              <Leaf
                key={`ch-${c.id}`}
                name={`${String(c.number).padStart(3, "0")}-第${c.number}章 ${c.title || "未命名"}`}
                badge="已保存"
                onClick={() =>
                  onOpenDoc ? onOpenDoc("chapter", c.number) : onOpenChapter?.(c.number)
                }
                onMenu={leafMenuFor(
                  `第${c.number}章 ${c.title || "未命名"}`,
                  () => (onOpenDoc ? onOpenDoc("chapter", c.number) : onOpenChapter?.(c.number)),
                )}
              />
            ))}
          </SubGroup>

          {/* 角色 */}
          <SubGroup label="角色" count={roles.length} open={open.role} onToggle={() => toggle("role")}>
            {roles.map((r) => (
              <Leaf
                key={`role-${r.id}`}
                name={r.name}
                badge="已保存"
                onClick={() => onOpenDoc?.("character", r.name)}
                onMenu={leafMenuFor(r.name, () => onOpenDoc?.("character", r.name))}
              />
            ))}
          </SubGroup>

          {/* 时间线（作为独立多开 tab，内容与第1章档案相同但独立标签） */}
          <Leaf
            name="时间线"
            badge="已保存"
            onClick={() => onOpenDoc?.("timeline", chapters[0]?.number ?? 1, "时间线")}
          />
        </Group>

        {/* 官方文档（只读） */}
        <Group
          label="官方文档"
          count={OFFICIAL_DOCS.length}
          open={open.official}
          onToggle={() => toggle("official")}
          readOnly
        >
          {OFFICIAL_DOCS.map((d) => (
            <Leaf
              key={d.name}
              name={d.name}
              badge="只读"
              muted
              onClick={() => onOpenDoc?.("official", d.name)}
              onMenu={leafMenuFor(d.name, () => onOpenDoc?.("official", d.name))}
            />
          ))}
        </Group>
      </div>

      {/* 叶子菜单 */}
      {leafMenu && (
        <>
          <div className="fixed inset-0 z-[70]" onClick={() => setLeafMenu(null)} />
          <div
            className="fixed z-[71] w-40 overflow-hidden rounded-md py-1 shadow-lg"
            style={{
              left: Math.max(8, leafMenu.x - 168),
              top: leafMenu.y,
              background: "rgb(255 254 252)",
              border: "1px solid rgb(229 226 219)",
            }}
          >
            <button
              onClick={() => {
                leafMenu.open?.();
                setLeafMenu(null);
              }}
              disabled={!leafMenu.open}
              className="block w-full px-3 py-1.5 text-left text-xs text-ink hover:bg-line/40 disabled:opacity-40"
            >
              打开
            </button>
            <button
              onClick={() => {
                void navigator.clipboard?.writeText(leafMenu.name);
                setLeafMenu(null);
              }}
              className="block w-full px-3 py-1.5 text-left text-xs text-ink hover:bg-line/40"
            >
              复制名称
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function Group({
  label,
  count,
  open,
  onToggle,
  readOnly,
  empty,
  children,
}: {
  label: string;
  count: number;
  open: boolean;
  onToggle: () => void;
  readOnly?: boolean;
  empty?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="mb-1">
      <div className="group flex items-center gap-1 px-2 py-1.5">
        <button onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
          <IconChevronDown
            size={12}
            className={"text-ink-3 transition-transform " + (open ? "" : "-rotate-90")}
          />
          <span className="text-[13px] font-medium text-ink">{label}</span>
          <span className="text-2xs text-ink-3">{count}</span>
          {readOnly && <span className="text-2xs text-ink-3">只读</span>}
        </button>
      </div>
      {open && (
        <div className="pb-1">
          {empty && <p className="px-6 py-1 text-2xs text-ink-3">{empty}</p>}
          {children}
        </div>
      )}
    </div>
  );
}

function SubGroup({
  label,
  count,
  open,
  onToggle,
  children,
}: {
  label: string;
  count: number;
  open: boolean;
  onToggle: () => void;
  children?: React.ReactNode;
}) {
  return (
    <div>
      <div className="group flex items-center gap-1 px-2 py-1 pl-4">
        <button onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
          <IconChevronDown
            size={11}
            className={"text-ink-3 transition-transform " + (open ? "" : "-rotate-90")}
          />
          <span className="text-xs text-ink">{label}</span>
          <span className="text-2xs text-ink-3">{count}</span>
        </button>
      </div>
      {open && <div>{children}</div>}
    </div>
  );
}

function Leaf({
  name,
  badge,
  muted,
  onClick,
  onMenu,
}: {
  name: string;
  badge?: string;
  muted?: boolean;
  onClick?: () => void;
  onMenu?: (e: React.MouseEvent) => void;
}) {
  return (
    <div className="group flex items-center gap-1.5 px-2 py-1 pl-7 hover:bg-line/40">
      <button
        onClick={onClick}
        className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        style={{ color: muted ? "rgb(108 109 114)" : "rgb(51 52 56)" }}
      >
        <IconDoc size={12} className="shrink-0 text-ink-3" />
        <span className="truncate text-xs">{name}</span>
      </button>
      {badge && <span className="shrink-0 text-2xs text-ink-3">{badge}</span>}
      {onMenu && (
        <button
          className="tool-btn shrink-0 opacity-0 group-hover:opacity-100"
          title="操作"
          onClick={onMenu}
        >
          <IconMore size={11} />
        </button>
      )}
    </div>
  );
}
