/** 旧稿设定类型体系（规格源：旧稿设定类型体系_深挖实测_20261130.md）
 *
 * 9 大类 + 「背景知识」8 子类。两级分类。
 */

export const ASSET_KINDS: { key: string; label: string; children?: { key: string; label: string }[] }[] = [
  { key: "character", label: "角色" },
  { key: "place", label: "地点" },
  { key: "item", label: "物品" },
  {
    key: "knowledge",
    label: "背景知识",
    children: [
      { key: "tech", label: "科技设定" },
      { key: "culture", label: "文化" },
      { key: "history", label: "历史" },
      { key: "org", label: "组织" },
      { key: "worldview", label: "世界观" },
      { key: "shuangdian", label: "爽点" },
      { key: "hook", label: "期待感钩子" },
      { key: "theme", label: "主题" },
    ],
  },
  { key: "org", label: "组织·势力" },
  { key: "event", label: "事件" },
  { key: "concept", label: "概念·规则" },
  { key: "species", label: "生物·种族" },
  { key: "magic", label: "魔法体系" },
  // 后端已有但不在旧稿 9 大类里的（canon 同步产物）
  { key: "suspense", label: "悬念" },
  { key: "setting", label: "设定" },
  { key: "outline", label: "大纲" },
  // 2026-12-09 新增（对标马良）：故事线节点 + 五段式伏笔。
  // 两者都由一键开书产出并落 canon/，canon_sync 已把 storyline 收进资产库。
  { key: "storyline", label: "故事线" },
  { key: "foreshadow", label: "伏笔" },
];

const LABEL_MAP: Record<string, string> = (() => {
  const m: Record<string, string> = {};
  for (const k of ASSET_KINDS) {
    m[k.key] = k.label;
    for (const c of k.children ?? []) m[c.key] = c.label;
  }
  return m;
})();

/** 英文 kind → 中文标签；未知的返回原名（不丢信息） */
export function kindLabel(kind: string): string {
  return LABEL_MAP[kind] ?? kind;
}
