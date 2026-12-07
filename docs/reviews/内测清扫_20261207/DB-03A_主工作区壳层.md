# 任务卡：DB-03A 主工作区壳层（侧边栏/按钮/目录/模式菜单/底栏）

> 派单：总控
> 优先级：P1（用户实测第一优先）
> 并行：可与 DB-02 / DB-04 / DB-05 同时开工
> 文件独占：`frontend/src/features/workspace/WorkspacePage.tsx` 壳层段、`frontend/src/styles/index.css` 侧栏段
> 后续：本卡回执后，`WorkspacePage.tsx` 交给 DB-03B；本卡不再改编辑器段
> 截止：D1 18:00

---

## 1. 用户实测问题（不是猜的）

用户原话：

> “我说的是侧边栏，和按钮，按钮都超出了侧边栏，你没看到吗？还有就是侧边栏拉这么宽，按钮没有跟着拉宽分布。”

对应截图：`C:\Users\Administrator\AppData\Local\Doubao\User Data\ClipboardTemp\ab473708-fc2c-4602-a04f-67aca1f7b4db.png`

具体现象：

- 侧栏约 243px 时，工具行 6 个按钮总宽超过侧栏内容区，最右边 √ 顶到/越过右侧边界。
- 侧栏拖到 320/380px 时，按钮仍按固定宽度挤在左边，右侧留一大片空白，不跟随拉宽分布。
- 工具行是 `排序/新建/档案` 三个带文字按钮 + `存储说明/删除当前章节/多章编辑` 三个纯图标按钮混排，语义和视觉权重不一致。

---

## 2. 根因（已由总控定位）

文件：`frontend/src/features/workspace/WorkspacePage.tsx` 原 L1506–L1554；`frontend/src/styles/index.css` 原 `.lbtn` / `.tool-btn`。

- 工具行原来是 `flex items-center gap-1 px-3`，不换行、不伸缩。
- `.lbtn` 是 `flex-shrink: 0`，按内容宽固定；`.tool-btn` 固定 `var(--h-sm)`。
- 243px 侧栏内容宽约 219px，6 个按钮加间距约 234px，**溢出约 15px**。
- 320px 侧栏内容宽约 296px，按钮仍按 234px 自然宽排布，**不 grow**，所以右侧空白。

---

## 3. 当前源码已有一版修复（不要回退）

总控已先落一版：

- JSX：工具行改为 `className="sidebar-tools"`。
- 三个文字按钮的 `<span>` 增加 `className={leftWidth < 270 ? "hidden" : ""}`。
- CSS 新增：
  ```css
  .sidebar-tools {
    display: grid;
    grid-template-columns: 1.25fr 1.25fr 1.25fr 1fr 1fr 1fr;
    align-items: center;
    gap: 4px;
    padding: 0 12px 10px;
  }
  .sidebar-tools .lbtn,
  .sidebar-tools .tool-btn { width: 100%; min-width: 0; }
  .sidebar-tools .lbtn { justify-content: center; padding-inline: 4px; }
  .sidebar-tools .tool-btn { justify-content: center; }
  .sidebar-tools .sidebar-tools-sep { box-shadow: inset 1px 0 0 rgb(var(--line)); }
  ```
- 已实测 1264×761：
  - 196 / 243 / 320 / 380 四档 `tools.scrollWidth === clientWidth`，无横向溢出。
  - 196/243 文字隐藏，6 个按钮均分；320/380 文字恢复，按钮继续均分。
  - 证据：`temp/20261207_sidebar_test/sidebar_196.png`、`sidebar_243.png`、`sidebar_320.png`、`sidebar_380.png`、`sidebar_metrics.json`。

**本卡要求：保留这版修复并复核；不要退回 flex 固定宽。若你认为 243 下全图标不可接受，可在自己的回执里提方案，但不得再让按钮溢出。**

---

## 4. 还要补的壳层审计（逐项实际点击）

### 4.1 侧栏

- 拖拽条：从右边边缘拖动 196 → 400；按钮行始终不溢出，正文不被挤成 0。
- 侧栏 4 个 tab：设定/章纲/目录/文档，逐个点击，列表/内容区必须变化，不许空白。
- 搜索框：输入关键词，结果变化；清空恢复。
- 绿色加号：文档模式新建章节；设定模式打开“新建设定/角色/悬念”菜单。
- 工具行 6 个按钮：
  - 排序：章节顺序变化；
  - 新建：新建章节且列表更新；
  - 档案：打开全书档案面板；
  - 存储说明：给出说明，不打开错误面板；
  - 删除当前章节：有确认；取消不删；确认后列表更新（测试书）；
  - √：进入/退出多章选择，出现勾选框/批量操作条。
- 多章选择：勾 2 章 → 批量导出/删除入口出现；取消后恢复。
- 章节行：单击打开；双击重命名（如果存在）；右键/更多菜单每一项点击都有响应。
- 左栏底部“全书档案/本书位置/进度条”点击有响应。

### 4.2 顶栏模式菜单

当前菜单应有 6 项（旧的“多章编辑”“单章切换”已删）：

1. 全景沉浸：点击后只留正文，Esc 能退出。
2. 极简打字：点击后左右栏收起/恢复。
3. 收起整个底栏：点击后最底下 32px 状态栏消失/恢复；不能只切 state 不变化。
4. 编辑提醒：正文上方提醒条出现/消失。
5. 提醒微动效：保持 disabled，不能假装可点。
6. 写作分析：打开 `PolishPanel` 的节奏 tab，**不能打开整章生成**。

验收：逐项点击前后截图 + DOM 可见变化；任何一项无变化按 P1 记录。

### 4.3 底栏与模式

- 底栏状态：字数、章节、体检入口、阅读复核、写作诊断 0 等，点击/显示是否一致。
- “收起整个底栏”后再点恢复；刷新后状态合理（不要求持久化，但不能卡死）。
- 窄屏 1024/1280 下正文不被底栏/侧栏遮挡。

---

## 5. 验收矩阵

至少四档窗口：1024×768、1280×800、1440×900、1920×1080。

每档记录：

- 侧栏 196/243/320/380 四档（可用 localStorage `moan:leftWidth` 或拖拽）。
- 工具行 `scrollWidth/clientWidth`、每个按钮 `right <= aside.right - 12`。
- 截图：每档至少 1 张；侧栏 243/320 各 1 张。
- 页面 `documentElement.scrollWidth === clientWidth`。
- 无按钮文字被切半、无图标重叠、无横向滚动。

---

## 6. 不做什么

- 不改功能清单、信息架构、快捷键、交互结构。
- 不改色系、字体、纸面、顶栏结构。
- 不改编辑器正文区/局部 AI（交给 DB-03B）。
- 不碰 `backend/`、`library/`、`storage/`、真实库。
- 不 commit / push，除非用户要求。

---

## 7. 回执

`docs/reviews/内测清扫_DB-03A_回执_20261208.md`：

- 修改文件与行段；
- 四档宽度指标 + 截图路径；
- 每个菜单项点击前后结果（PASS/FAIL + 证据）；
- 未修项；
- 明确“壳层已冻结，可交给 DB-03B”。
