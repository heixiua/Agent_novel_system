# 小说工坊 · dsh-novel-studio

DSH 插件：把「AI 小说生产系统」的命令行能力做成界面，不再靠终端管控。

左侧栏出现一个书本图标，点开是整块面板。

## v2（2026-11-09）：游戏模式 + 导演台

默认进入 **深色游戏存档界面**，隐喻「你当 GM、AI 当执行者」：

- **队伍栏**（左）：24 实体按阵营分组，点角色切换 → 中间看装备格/账本/关系/事件时间线/相关伏笔
- **任务日志**（右）：伏笔三态（进行中/已触发/已完成/⚠过期），伏笔验收从翻数据库变成看任务栏
- **导演台**（右上，★灵魂）：给下一章排片（挂彩/获得/失去/状态/装备/回收伏笔），排片作为
  GM 硬指令注入细纲与正文；全流程归档后自动**双向对账**，没落实的标红待验收。
  参考 Questquill 的 consistency checker，但更进一步：安排 ↔ 成文对照。
- 顶部可切回「创作流水线」（原来的细纲/正文/质检/全流程按钮，一个没删）

设计文档见 `repo/工坊v2_游戏化设计.md`。排片方案 A（章节级），`state_events.beat`
字段预留供方案 B（节拍级时间轴）平滑升级；深色风格用主题变量兜底，不引第三方库。

## ⚠️ 部署：源码 ≠ 正在运行的副本（必读）

实测 profile 里的 `dsh-novel-studio` 会被 pnpm 变回**真实复制**，改源码后界面仍旧加载旧副本。
不要 `Copy-Item` 进 node_modules（会破坏 `.modules.yaml`，曾连带毁掉对话功能）。正确做法：

1. 完全退出 DSH 全部 `DeepSeek Harness.exe` 进程（任务管理器结束进程树，不是关窗口）
2. 双击运行 `sync-to-profile.cmd`（自动：检查 DSH 已退出 → 旧副本改名留底 → 建 junction
   指向源码 → 校验透过 junction 读到的是 v2 源码 → 失败自动回滚）
3. 启动 DSH，打开「小说工坊」即游戏模式

Host 半（`lib/service.js` 的新 action）不热加载，**必须重启 DSH 才生效**；之后改源码重启即生效，
不必再跑同步脚本、更不要在 profile 里 `pnpm install`（会覆盖 sharp，见下方第 4 节）。

## 原有界面（创作流水线）

书单切换、进度与伏笔风险、细纲/正文/质检/全流程按钮、实时运行日志、章节阅读、新建书。

## 架构

```
浏览器（client.js，只 require('react')）
   │  POST api/novel-studio {action, ...}
Host（index.js + lib/，只用 node: 内置模块）
   │  spawn .venv\python novel_api.py <action>
Python（repo/01_代码/tool_scripts/）
   └  book_context / hermes_pipeline / world_check / tracking …
```

**为什么中间要 `novel_api.py`**：原有脚本只会 print 中文给人看，界面解析不了。
这一层把同一批操作包成 JSON 动作，**插件和命令行共用一份实现**，不会出现
「界面能做但命令行不能」或两套逻辑漂移。

**为什么长任务走 JobRunner**：写一章要 5–20 分钟，HTTP 请求挂着等会超时。
`start()` 立刻返回 jobId，界面每 1.5 秒增量拉日志，脚本用
`__NOVEL__ {"step":…,"percent":…}` 单行上报结构化进度。

## 配置

`cordis.patch.yml` 里两项必须对：

```yaml
novelRoot: "…/repo/01_代码/tool_scripts"   # 含 novel_api.py
pythonPath: "…/.venv/Scripts/python.exe"              # 装了 chromadb/openai 的 venv
```

用系统 python 会因缺依赖失败——这不是插件问题，是解释器选错。

## ⚠️ 改这个插件前必读（两条踩过的坑）

### 1. client 半必须声明 `inject: ['slots']`

```js
return {
  inject: ['slots'],     // ← 漏了这行，整个 DSH 起不来
  apply(ctx) { ctx.slots.inject(...) },
}
```

客户端插件框架靠 `inject` 决定「等这些服务就绪再调用 apply」。漏声明就等于
在依赖未就绪时使用它，入口永远停在 `loading`，web boot 判定：

```
Error: web boot: 1 entry did not activate
dsh-novel-studio: loading
```

**应用直接无法启动**。只声明真正用到的服务；本插件没走 `ctx.locale`，
所以不声明 `locale`（自带内联字典）。

### 2. 侧栏行由 entry metadata 构建，`label` 是必需的

```js
ctx.slots.register({
  name: 'sidebar.panellist',
  id: 'novel-studio',
  order: 26,
  label: () => '小说工坊',     // ← 这是行上显示的文字
}, NovelIcon)                  // ← 这是图标
```

`label` 缺了会得到一个**空白但仍可点击**的按钮（不是没有按钮）——比不显示更难查。

### 3. 改 profile 配置不要用 PowerShell 的 `Set-Content -Encoding UTF8`

Windows PowerShell 5 的 `-Encoding UTF8` **默认写 BOM**。DSH 启动时对
`profile/package.json` 直接 `JSON.parse`，BOM 不是合法 JSON 字符，Host 当场死：

```
DesktopHostFatalError: Unexpected token '﻿', "﻿{" is not valid JSON
```

改配置请用 Node 写（`fs.writeFileSync`，默认无 BOM），或写完用
`[System.IO.File]::WriteAllBytes` 去掉前三字节 `EF BB BF`。

### 4. 源码改动不会自动进 profile（**已用目录联接解决**）

历史上 `pnpm install` 装进来的是**真实复制**（不是符号链接），改完源码必须重装：

```bash
cd C:\Users\Administrator\.dsh\profiles\desktop
pnpm install --force      # ← 危险，见下
```

**这个做法已经废弃。** 现在安装位置是一个**目录联接（junction）**，直接指向源码目录：

```
profile\node_modules\dsh-novel-studio  ⟶  D:\...\Agent_novel_system\01_代码/Agent_Novel
```

改源码 → DSH 重启即生效，**不需要任何 install 操作**。

> ⚠️ **绝对不要在这个 profile 里跑 `pnpm install` / `--force`**
>
> 它会把联接替换回真实复制，并且触发一个已存在的隐患：profile 里
> `@xenova/transformers` 依赖 `sharp 0.32.6`（libvips 8.14.5），而 DSH 应用自带
> `sharp 0.35.5`（libvips 8.18.7）。两者都有同名 `libvips-42.dll`，Windows 按
> 文件名去重，旧版一旦先进进程，新版的 `.node` 就缺 9 个导出函数 →
>
> ```
> Could not load the "sharp" module using the win32-x64 runtime
> ERR_DLOPEN_FAILED: The specified procedure could not be found
> ```
>
> 结果：**整个对话功能不可用**。修复由 WorkBuddy 做过（把 profile 里的
> sharp 换成转发层，指向应用自带 0.35.5，原件备份在
> `profile\_repair-backup-20261107-182917\sharp-0.32.6`），但 `pnpm install`
> 会按 lock 把它覆盖回 0.32.6，事故复发。

如果联接丢了需要重建（管理员或普通用户均可，`/J` 不需要管理员）：

```cmd
cd /d "C:\Users\Administrator\.dsh\profiles\desktop\node_modules"
rmdir /S /Q dsh-novel-studio
mklink /J dsh-novel-studio "D:\桌面\xdf\Agent novel\Agent_novel_system\01_代码/Agent_Novel"
```

## 自检

改完先跑契约检查，能在重启前抓出上面 1、2 两条：

```bash
node check-contract.mjs
```

它会模拟浏览器加载 `client.js`，断言：loader id 等于包名、`inject` 含
`slots`、`sidebar.panellist` 有 label、`main` 有 key。

## 动作一览（HTTP / 命令行两用）

| action | 说明 | 类型 |
|---|---|---|
| `books` | 书单 + 活动书 | 同步 |
| `status` | 进度/事实/伏笔风险 | 同步 |
| `chapters` | 章节清单 | 同步 |
| `read` | 读一章正文 | 同步 |
| `rules` | 该书生效规则 | 同步 |
| `outline` / `write` / `check` / `pipeline` | 生产动作 | 长任务 |
| `initBook` | 建新书骨架 | 长任务 |
| `gameState` | 队伍栏+任务日志+导演台 一次性数据源 | 同步 |
| `planAdd` / `planDelete` / `planSetApplied` | 排片增删/人工标记落实 | 同步 |
| `planReconcile` | 排片 ↔ 成文对账 | 同步 |
| `planTimeline` | 角色事件时间线 | 同步 |
| `jobStatus` / `jobList` / `jobCancel` | 任务管理 | 同步 |

命令行等价物：

```bash
python novel_api.py status
python novel_api.py read --chapter 3
python novel_api.py pipeline --chapter 6
```

## 已知边界（第一版）

- 正文**不能**在界面里在线编辑（改稿请在编辑器里改，界面负责读与产出）
- 不做多书并行生产（书可以切，任务一次跑一个）
- 总纲流水线（3 版 PK）还没接进面板，先用 `outline_pipeline.py`
