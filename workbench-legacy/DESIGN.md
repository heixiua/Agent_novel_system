# DESIGN.md · 墨案工作台设计系统

> 建立依据：`taste-skill/references/system.md`（15.7KB 硬规范）+ `impeccable detect` 实测数据。
> 这份文件是**唯一的设计权威**。改 UI 前先读它，不要再凭感觉。
> 最后更新：2026-11-30

---

## 一、这个界面是什么

**Mode = Operate**（impeccable 的四种模式之一）。
用户来这里**完成任务**（写小说、审稿、管资产），不是被说服、不是浏览作品。

Operate 模式的设计原则：
- 可扫读性、一致性、真实使用场景 > 表达欲
- 品牌感活在**精确的细节**里，不在装饰里
- 克制就是野心

---

## 二、间距尺度（唯一一套）

```
--s-1: 4px    --s-2: 8px    --s-3: 12px   --s-4: 16px   --s-5: 24px
--s-6: 32px   --s-7: 48px   --s-8: 64px   --s-9: 96px   --s-10: 128px
```

**所有 margin / gap / padding 只能从这 10 个值里取。** 不许出现 5px、7px、10px、13px、18px 这类野值。

---

## 三、字号档（4-9 档，不许散）

| 用途 | 字号 | 字重 | 行高 |
|---|---|---|---|
| 正文（用户读的内容） | **16px** | 400 | 1.72 |
| 次级正文 | 14px | 400 | 1.6 |
| 标签/元信息 | 13px | 500 | 1.5 |
| 小字（最小，不许再小） | 12px | 400 | 1.5 |
| 区块标题 | 17px | 600 | 1.4 |
| 页面标题 | 20px | 600 | 1.3 |
| 大标题 | 24px | 600 | 1.25 |

**铁律**：
- **没有任何文字小于 12px**（taste-skill 明确："Nothing under 13px"，我们放宽到 12 但不能再低）
- 正文 16px 起，不许 14px 段落
- 同一种元素全站同一个字号

---

## 四、对比度（硬指标，impeccable 会查）

| 层级 | 用途 | 最低对比度 | 当前值 |
|---|---|---|---|
| `--ink` | 正文、标题 | **7:1+** | `#282828` = 14.24:1 ✓ |
| `--ink-2` | 次级文字、标签 | **4.5:1+** | `#6e6e6e` = 4.92:1 ✓ |
| `--ink-3` | 元信息、时间、占位符 | **4.5:1+** | `#737373` = 4.58:1 ✓ |
| 大字号(24px+)弱化 | 非活跃行 | 3:1+ | — |

**深色主题**：`--ink #e8eef4`(14.90:1) / `--ink-2 #9aa8b5`(7.17:1) / `--ink-3 #8a98a5`(5.90:1)

**禁止**：任何 `#999` 或更浅的灰做文字色。

---

## 五、字体

```css
--font-sans: "Segoe UI Variable Display","Segoe UI","SF Pro Display",
             -apple-system,"PingFang SC","Source Han Sans SC",
             "Noto Sans CJK SC","Microsoft YaHei UI",sans-serif;
--font-read: "Noto Serif CJK SC","Source Han Serif SC","Songti SC",serif;
```

**界面用无衬线（硬），正文用衬线（软）**——这个对比是这个产品的基本性格。

**禁止用 Inter / Roboto / Geist / Plus Jakarta Sans / Space Grotesk**（impeccable 会报 overused-font）。

---

## 六、颜色

- **界面 90-95% 中性**。颜色来自内容，不来自装饰。
- **一个近黑墨色**（暖调，绝不用 #000）做文字、发丝线、按钮边框。
- **最多一个强调色**：`--accent` 墨绿，只用在①主按钮填充 ②焦点环 ③链接 ④状态标记。**不超过屏幕面积 3%**。
- 发丝线用墨色的 12-15% 透明度，不用纯灰。

当前色值：
```css
--ground:#fbfbfa; --surface:#fefefc; --panel:#fefefc;
--ink:#282828; --ink-2:#6e6e6e; --ink-3:#737373;
--accent: 墨绿（主按钮/焦点/链接）
```

---

## 七、边框与阴影（二选一，不许都有）

**铁律**：一个元素要么有 border，要么有 shadow，**不许同时有**。

- 默认内容面**不加 border 也不加 shadow**——靠排版、间距、对齐、轻微底色差分区
- border 只在表达**交互或语义边界**时加：表单控件、选中/焦点态、警告/错误态、表格分隔、拖放目标、浮层
- shadow 只给**浮层**（弹窗、菜单、悬浮卡）和临时抬升
- **禁止嵌套带边框的卡片**

---

## 八、动效

- 只动 `transform` 和 `opacity`。**不许动 `grid-template-columns`**（impeccable 报的 10a 问题）
- 三态切换用 transform + opacity 过渡，200ms 左右
- 尊重 `prefers-reduced-motion`（已实现）

---

## 九、组件规范

### 按钮
- 一个圆角族（`--radius: 6px`），全站统一
- 主按钮：`--accent` 填充 + 白字
- 次按钮：透明底 + `--line` 边框
- 幽灵按钮：纯文字 + hover 时轻微底色

### 卡片
- **不加 border 不加 shadow**（除非是浮层）
- 靠 24px 间距 + 排版层次区分

### 发丝线
- 1px，墨色 12-15% 透明度
- 只在真正需要分隔时用，能用留白就不用线

---

## 十、当前待办（按 impeccable 诊断）

| 问题 | 状态 |
|---|---|
| low-contrast 11 处 | ✅ 已修（M1） |
| overused-font Inter | ✅ 已修（M2） |
| transition grid-template-columns | ⬜ 待修（impeccable 报 10a） |
| 颜色硬编码超出 tokens | ⬜ 待修（impeccable 报 48 行多处） |
| repeating-gradient 横格线 | 保留（功能不是装饰） |
| 巨型文件 no-giant-files | ⬜ 待修（M3 拆分中） |

---

## 十一、怎么验收

```powershell
$env:IMPECCABLE_BIN="$env:USERPROFILE\.impeccable\bin\0.1.32\impeccable-windows-x64.exe"
& "$env:USERPROFILE\.dsh\skills\impeccable\scripts\impeccable.cmd" detect index.html
```

**验收标准：0 anti-patterns。**

改 UI 前先跑一次，改完再跑一次。不要凭感觉。
