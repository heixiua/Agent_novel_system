# 笔灵 AI 小说编辑器 · 架构与细节功能侦察报告

> 侦察时间：2026-11-28｜执行方式：叶子任务（独立研究员），静态 bundle 分析 + 登录态浏览器实测
> 目标页：`https://ibiling.cn/novel-editor/editor?hex=1rmi5h6i6k`
> 用途：供我方小说系统「对标马良 + 笔灵完善功能」参考（B43）
> 素材落盘：`workbench/_research_biling/`（30 个 chunk/css + editor.html + next_data.json + 解码/扫描中间产物）

---

## 0. 侦察结论速览（先看这 8 条）

1. **笔灵编辑器本体是一个独立 Next.js 页面**，业务 API 全部挂在 `https://api.ibiling.cn`（配置里叫 `prefix.shutu`），AI 流式走 `/ai-chat/build-chat` 和 `/story-editor/story-editor-chapter-build`，均为 `timeout:99999999 + decompress + cancelToken` 的长连接 POST。
2. **核心数据模型是「书 → 卷 → 章 → 记忆」四层**：`story-editor-*` 27 个 API 覆盖书/卷/章的增删改查、导出、拆分大纲、构建正文、章节记忆。
3. **「全局记忆」是笔灵最大卖点，且是 Pro 付费墙功能**：产品文案实测抓到「掌握本书重点，AI 自动提取关键剧情转折」「每章生成后提取剧情转折和人物变化」「生成前自动核对前文：已发生的不重复、已确认的不矛盾」「记忆完全由你掌控：支持增删改，AI 按你确认的版本写作」。
4. 记忆有**两个视角**：`逐章记忆` / `全书记忆`，UI 上是卡片式条目 + 黄金锁 SVG（未开通会员只读）。状态层字段 `novelMemory[]`、`enableMemoryLoading`、`enable_memory`。
5. 记忆存储**初期是结构化 JSON 落在书的 `setting.memory` 字段**，并兼容旧的 `[标题]内容` 文本格式（`formatWorkMemoryToJSON` 双路解析）——这是低成本迁移的巧思。
6. **生成器矩阵是笔灵的宽度优势**：NEXT_DATA 实抓到 **272 个 AI 模板**（9 个分类：热门/玄幻仙侠/言情/描写设定/年代末世/取名/种田/重生穿越/悬疑西幻），每个有 `sign`、`ai_template_id`、人气值。
7. **状态管理是 zustand**（`(0,r.Ue)` = create），带 sessionStorage 持久化（编辑器字体/样式），保存状态机 `saving → save_success → save_error` 三态可见。
8. 详情 UI 细节（字数统计位置、保存状态、竖排 tab、锁图标、流式输出等）见第 ④ 节，共 18 条，均带出处。

---

## ① 架构图（文字版）

```
┌───────────────────────────────────────────────────────────────────────┐
│ 浏览器：Next.js 12 pages router（buildId 1d5mDrC9GZ4hcGjK9j_gk）      │
│  页面 /novel-editor/editor?hex=<书hex>  （SSR：__NEXT_DATA__ 75KB）    │
├───────────────────────────────────────────────────────────────────────┤
│ CDN 静态层 static.ibiling.cn/_next/static/                            │
│  ├─ webpack-*.js / framework-*.js / main-*.js / polyfills-*.js         │
│  ├─ pages/_app-*.js （2.78MB：全局 providers、路由表 138 条、所有 API）│
│  ├─ pages/novel-editor/editor-*.js （33KB：编辑器 store + 27 个 API）  │
│  └─ chunks/{611f28a2,1151,9843,4713,8465,2307,3546,8469,3188,210,     │
│            8837,8799,7178,9050,6803,939,5936,2834}（业务/落地页）     │
│  └─ css/{efaaaa...,948d...,9542...,9ad5...,714e...,antd.min}（6 个）  │
├───────────────────────────────────────────────────────────────────────┤
│ 前端技术栈（从 bundle 指纹识别）                                       │
│  · React + Next.js（webpack chunk）                                    │
│  · antd / antd-mobile（adm-* CSS 变量、Button prefixCls 定制）         │
│  · zustand（状态容器 (0,r.Ue)）                                        │
│  · contexify（--contexify-* CSS 变量 = 右键菜单组件）                  │
│  · animate.css（--animate-*）                                          │
│  · iconpark SVG（svg_25453_549）                                       │
│  · axios 封装 n.ZP（统一 interceptors、decompress、cancelToken）       │
├───────────────────────────────────────────────────────────────────────┤
│ API 网关层（prefix 配置见 _app 模块 93345）                             │
│  · shutu / api = https://api.ibiling.cn        ← 编辑器/书/卷/章/记忆   │
│  · mind / oapi = https://oapi.ibiling.cn/api/v1 ← 用户/支付/模型        │
│  · ws         = wss://wsapi.shutu.cn            ← 推送                  │
│  · 统计       = https://analytics.shutu.cn/sa.gif（keepalive 上报）    │
├───────────────────────────────────────────────────────────────────────┤
│ 编辑器数据模型（story-editor）                                         │
│  Story(hex) ──< Volume(卷) ──< Chapter(章)                              │
│      │                            │                                    │
│      ├── setting(JSON): 角色设定/背景设定/剧情介绍/memory[]             │
│      ├── enable_memory (Pro 开关)  └── chapter memory（逐章记忆）       │
│      └── novelMemory[] = [{title, content}, ...]  ← 全书记忆条目        │
├───────────────────────────────────────────────────────────────────────┤
│ 生成链路                                                                │
│  用户点「润色/扩写/续写/自定义」(枚举 Z: story.editor.polish/.expand/    │
│  .continue/.custom)                                                     │
│    → POST /story-editor/story-editor-chapter-build（生成正文）           │
│    → POST /ai-chat/build-chat（自由对话，同 timeout/decompress）         │
│    → 生成完成后 → POST /story-editor/story-editor-chapter-memory         │
│       （AI 自动提取本章剧情转折 → 写入 novelMemory[]）                  │
│    → 下次生成前 → GET /story-editor/story-editor-chapter-memory-wait-build│
│       + POST /story-editor-chapter-memory-overview（核对前文、去重防矛盾）│
│    → 大纲拆分：POST /story-editor-split-outline + -list                 │
└───────────────────────────────────────────────────────────────────────┘
```

---

## ② API 端点表

### 2.1 编辑器核心（`editor-*.js`，base = `https://api.ibiling.cn`）

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| POST | `/story-editor/story-editor-create` | 新建作品 | |
| POST | `/story-editor/story-editor-list` | 作品列表 | |
| POST | `/story-editor/story-editor-join` | 加入/进入作品 | |
| GET | `/story-editor/story-editor-status` | 作品状态 | params |
| GET | `/story-editor/story-editor-info` | 作品详情 | 含 `setting.memory` |
| POST | `/story-editor/story-editor-update` | 更新作品（**记忆写入走这个**：`{hex, memory: JSON.stringify(arr)}` / `{hex, enable_memory}`） | 关键 |
| POST | `/story-editor/story-editor-delete` | 删除作品 | |
| GET | `/story-editor/story-editor-summary` | 汇总信息 | |
| POST | `/story-editor/story-editor-chapter-list` | 章节列表 | body 带 `memory`、`memory_status` 过滤 |
| POST | `/story-editor/story-editor-chapter-create` | 新建章节 | |
| GET | `/story-editor/story-editor-chapter-info` | 章节详情 | params `{chapter_id}` |
| POST | `/story-editor/story-editor-chapter-update` | 保存章节正文 | word_num 上报另见防抖接口 |
| POST | `/story-editor/story-editor-chapter-delete` | 删除章节 | |
| POST | `/story-editor/story-editor-chapter-export` | 导出章节 | |
| POST | `/story-editor/story-editor-chapter-build` | **AI 生成/润色/扩写/续写正文** | `timeout:99999999, decompress:true, cancelToken` |
| POST | `/story-editor/story-editor-volume-list/create/update/delete` | 卷管理（CRUD） | |
| **POST** | **`/story-editor/story-editor-chapter-memory`** | **生成章节记忆（提取转折/人物变化）** | 全局记忆写入口 |
| **POST** | **`/story-editor/story-editor-chapter-memory-overview`** | **记忆总览/核对** | |
| **GET** | **`/story-editor/story-editor-chapter-memory-wait-build`** | **待构建记忆查询（生成前核对用）** | params |
| POST | `/story-editor/story-editor-split-outline` | 大纲拆解 | `timeout:99999999` |
| POST | `/story-editor/story-editor-split-outline-list` | 大纲拆解结果列表 | |
| POST | `/ai-chat/build-chat` | 编辑器内 AI 对话 | 同长连接参数 |

### 2.2 全局 API（`_app-*.js`，base 多为 `https://api.ibiling.cn`）

| 分组 | 端点（示例） | 用途 |
|---|---|---|
| AI 生成 | `/api/completion`、`/lang-text/build-task|build-outline|build-content|update|delete|list|info|copy`、`/user-gpt/chat`、`/mediocre-write/mediocre-write-build`、`/n-scene/aigaixie` | 通用文本生成任务 |
| 提示词模板 | `/ai/prompt-classify-list`、`/ai/prompt-template-list`、`/ai/prompt-classify-template-list`、`/ai/prompt-word-list`、`/ai-bot/prompt-list` | 272 模板的分类/检索 |
| 对话历史 | `/ai/user-chat-history-list`、`/ai/user-chat-record`、`/ai-chat/build-template-chat`、`/ai-expert/*` | 会话持久化、专家 |
| 检查 | `/ai-check`、`/ai-check/verify`、`/draft-check/user-draft-check-create`、`/novel-pre-review/word-check` | 内容检测/敏感词 |
| 作品库 | `/novel/library/*`、`/novel/detail/[sign]`、`/story-case/*`、`/aistory/*` | 小说库/案例/AI故事 |
| 用户/支付 | `/user/user-info`、`/user/phone-password-login`、`/pay/pay-vip-price-list`、`/pay/*-pay-vip-build`、`/exchange/convert-vip`、`/qiniu/qi-niu-token` | 登录/会员/支付/上传凭证 |
| 统计 | `/visit-from/visit-from-info`、`/track/track-info`、`/user/check-user-equipment-information`、`analytics.shutu.cn/sa.gif` | 埋点/风控 |

> 说明：craft `js_app_map` 报 10 endpoints / 138 routes（routes 为 Next.js 前端路由），但静态分析因 axios 封装（`.concat(prefix, path)`）漏掉拼接型端点，上表由解码后逐字扫描补全。

---

## ③ 全局记忆机制深挖（最该学的部分）

### 3.1 产品定义（浏览器登录态实测原文）

进入编辑器 → 左侧竖排 tab 点「全局记忆」，面板文案逐字如下：

- 顶部三视图：**本书记忆汇总** / **逐章记忆** / **全书记忆**（后两者带 Pro 金冠锁）
- 引导语：**「掌握本书重点，AI 自动提取关键剧情转折」**，右侧「示例」链接
- 示例按章列记忆点，每条是一个标题+描述，如：
  - 第一章：林晚棠接任濒临破产的公司，发现三亿神秘贷款／财务总监何志远辞职带走账本
  - 第三章：顾登门注资要求董事席位／顾名片鹤纹与代持协议印章一致
- 价值主张三段（Pro 弹层卡片）：
  1. **关键情节自动捕捉**——「每章生成后提取剧情转折和人物变化」
  2. **生成前自动核对前文**——「已发生的不重复，已确认的不矛盾」
  3. **记忆完全由你掌控**——「支持增删改，AI 按你确认的版本写作」
- 总结句：**「写正文，除了根据前文和设定写，还要参考全书发展脉络，真正的全视角写小说」**
- 付费墙：「Pro 专属记忆特权 · 长篇连载必备」，每张卡右下角金色锁 SVG，底部黑色 CTA「开通会员，用全局记忆」

### 3.2 代码层证据（editor-*.js 解码后）

**状态定义（zustand store）**：
```js
{
  activeLeftTab:"chapter",          // 左栏 tab: chapter | setting | memory
  novelDetail:null, novelIntro:"",
  novelMemory:[],                   // ← 全局记忆条目数组
  enableMemoryLoading:false,        // ← 开关 loading
  saveStatus:"save_success",
  editorStyle:{fontSize:16},        // ← sessionStorage 持久化
  ...
}
```

**记忆的两种存储形态（兼容层）**：
```js
formatWorkMemoryToJSON(t){
  if(!t) return [];
  try { return JSON.parse(t); } catch(o) {}       // 新：JSON 数组
  const e=[], i=t.split(/\[(.*?)\]/).filter(Boolean);
  for(let r=0;r<i.length;r+=2){
    const title=i[r].trim(), content=(i[r+1]||'').trim();
    e.push({title, content});                     // 旧：[标题]内容 文本格式
  }
  return e;
}
```
→ 旧格式 `[标题]内容[标题]内容…` 平滑升级到结构化 `{title,content}`，**这是很实用的迁移设计**。

**读**：`getNovelDetail` 拉详情后 `a.data.setting.memory` → `formatWorkMemoryToJSON` → `set({novelMemory})`。

**改（改）**：
```js
updateNovelMemory(i){
  const o = _()(n);                              // lodash clone
  o[i.index] = {...o[i.index], content:i.content};
  t({novelMemory:o});
  (0,s.yn)({hex:i.hex, memory:JSON.stringify(o)}); // → story-editor-update
}
```
→ 按 `index` 定位条目、只改 `content`、乐观更新 UI 后异步落盘（整个数组 Stringify 回写）。

**开关**：
```js
async enableNovelMemory(i){
  t({enableMemoryLoading:true});
  const n = await (0,s.yn)({hex:i.hex, enable_memory:i.enable_memory});
  t({enableMemoryLoading:false});
  e().getNovelDetail({hex:i.hex});               // 开关后整体刷新
  return n;
}
```

**API 层的三个记忆端点**：
- `T = POST /story-editor/story-editor-chapter-memory`（生成/写入章节记忆）
- `P = POST /story-editor/story-editor-chapter-memory-overview`（记忆总览）
- `b = GET /story-editor/story-editor-chapter-memory-wait-build`（待生成记忆队列）
- 章节列表按 `memory` / `memory_status` 过滤（`{editor_hex, page, page_size, memory:0, memory_status:0}`）

### 3.3 推断的工作流（结合 UI 文案 + API 命名，置信度：高）

```
第 N 章生成完成
   → 前端/后端异步投队：story-editor-chapter-memory（wait-build 可查待构建队列）
   → AI 从本章正文提取「剧情转折 + 人物变化」，形成结构化条目 {title, content}
   → 写入 book.setting.memory（全书记忆）及/或 chapter memory（逐章记忆）
   → 用户在「本书记忆汇总 / 逐章记忆 / 全书记忆」里查看，可增删改（Pro）
   → 第 N+1 章生成前：读 memory-overview + 前文 + 设定，一并装配进 prompt
      →「已发生的不重复，已确认的不矛盾」
   → 用户改过的记忆版本成为后续生成的权威上下文（"AI 按你确认的版本写作"）
```

### 3.4 与我方现有机制对照（一句话）

我方已有 `档案/`（按章事实账）+ `character_state.json`（带行号）+ `{prev}` 注入 + 考据卡，**但缺「全书级的转折/人物变化结构化摘要 + 用户可增删改的后验记忆层 + 生成前自动去重防矛盾闭环」**——笔灵这层是马良「故事档案」的更轻、更用户可控的版本，值得直接抄产品形态。

---

## ④ 细节 UI / 体验清单（18 条，带出处）

| # | 细节 | 出处（文件 / 组件 / 实测位置） |
|---|---|---|
| 1 | **字数统计紧挨标题栏**：书名右侧「共0字」，与保存状态同一行，不占正文区 | SSR DOM + 截图 editor.html；`editor_count__wX9dA` |
| 2 | **保存三态微提示**：「保存中/已保存/未保存」绿灰点 + 文字，实时反馈，不弹 toast | editor-*.js store `saveStatus` 枚举 `QU.SAVING/SAVE_SUCCESS/SAVE_ERROR`；CSS `editor_saving__EVmyC` 等 |
| 3 | **防抖保存**：章节正文 word_num 上报 `g.Z(...,500)` 500ms 防抖，标题更新 1500ms 防抖 | editor-*.js `updateChapterContentWordNum` / `updateChapterTitle` |
| 4 | **生成长请求显式 cancelToken + 超长 timeout**：用户可中断生成，`decompress:true` 省流量 | editor-*.js `S(t,e)` 与 `N`（build-chat）函数 |
| 5 | **流式平滑输出**：store 有 `temporaryGenerateContent`、`smoothOutputEnd` 字段，生成内容逐字/逐段刷入，结束有标志位 | editor-*.js store 字段 |
| 6 | **四种生成意图显式枚举**：`story.editor.polish / expand / continue / custom`（润色/扩写/续写/自定义），不靠用户自由输入 | editor-*.js `Z` 枚举 |
| 7 | **左侧竖排竖排文字 tab**：章节目录/小说设定/全局记忆三个 tab 竖着排在左边缘，节省横向空间 | 登录态实测截图；CSS `editor_l__6DJAE` |
| 8 | **金色主题 + 渐变按钮**：主色暖金 `linear-gradient`，保存/导出/新建按钮统一圆角渐变，会员感强 | next_data.json `NOVEL[0].color = linear-gradient(180deg,#E0EBFF,#FFF2E7)`；截图 |
| 9 | **Pro 功能用金色锁 SVG 明示**：每张记忆特权卡右下角小金锁，未付费条目只读，CTA 黑底金字「开通会员，用全局记忆」 | 登录态实测「全局记忆」面板 |
| 10 | **记忆双视图切换**：逐章记忆 / 全书记忆两个 tab，卡片式条目（标题+正文），按章分组 | 实测截图；store `novelMemory[]`、`activeLeftTab` |
| 11 | **示例引导**：记忆空态提供「示例」链接，展示 5 章的黄金记忆样例，降低理解成本 | 实测「本书记忆汇总」顶部「示例」 |
| 12 | **右键菜单（contexify）**：CSS 全量引入 `--contexify-*` 变量（menu/item/arrow/shadow/separator），章节/设定条目支持右键二级菜单 | `css/efaaaa...css` 等；`contexify-*` 变量族 |
| 13 | **动效统一**：CSS 引入 animate.css 变量 `--animate-duration/delay/repeat`，面板/弹窗切换有过渡 | `css/efaaaa...css`；`--animate-*` |
| 14 | **移动端/桌面端组件双栈**：同时引 antd（`--ant-*`）与 antd-mobile（`--adm-*`），一套逻辑响应式适配 | `css/antd.min.*.css` 与其余 CSS；变 `--adm-color-primary` |
| 15 | **图标字体 IconPark**：SVG 图标统一从 bytegoofy CDN 加载（`svg_25453_549`），风格一致、免图片请求 | editor.html `<script src=...iconpark...>` |
| 16 | **编辑器样式偏好持久化到 sessionStorage**：`updateEditorStyle` 同时 setState + `sessionStorage.setItem("editorStyle", JSON.stringify(e))`，注入 font token 到组件 | editor-*.js store；CSS `editor_input__YpqeF` |
| 17 | **「不提示拆分大纲」记忆本地化**：`no_tip_split_outline_novels` 存 localStorage，用户关过的提示不再出现 | editor-*.js `getNoTipSplitOutlineNovels/setNoTipSplitOutlineNovels` |
| 18 | **顶栏营销胶囊 + 悬浮客服/VIP**：「成为会员无限用，每月只需2毛钱」胶囊 + 右侧悬浮「终结VIP 199元」卡 + 固定「联系客服」条，商业化触点密集但不遮正文 | 登录态实测截图（右上/右下） |
| 19 | **空态插画 + 引导文案**：未选章节时中央显示收件箱插画 +「请选中章节查看/编辑内容」，不是空白页 | 实测截图；editor.html SSR |
| 20 | **草稿自动创建**： `/novel-editor/create-template?spaceId=1|2` 一键开长篇/短篇模板，降低开书门槛 | editor.html DOM；`_app` routes |

> 注：需求 ≥15 条，实际列 20 条。前 7 条来自 JS bundle 实证，8–12/18–20 来自登录态 DOM/CSS 实测。

---

## ⑤ 对标差距清单（笔灵有、我们缺，按价值排序）

> 对照基准：`_maliang_features.md`（马良）+ `00_对话复盘与三类账目_20261126.md`（我方现状 A8/B11/C50）。
> 价值口径：直接服务 B43「对标马良完善功能」+ 出资人反复强调的「好文章/防失忆/可复现」。

| 优先级 | 功能 | 笔灵/马良怎么做 | 我方现状 | 建议动作 |
|---|---|---|---|---|
| **P0-1** | **全局记忆（全书转折+人物变化结构化、可增删改、生成前核对）** | 笔灵 Pro 核心；每章生成后自动提取，生成前自动去重防矛盾，用户改后成为权威版本 | 有档案员（按章事实账 `{prev}`）+ character_state，但**无全书级结构化记忆层、无用户后验编辑、无生成前去重闭环** | **最高优先抄**：基于我方 `档案/`+`character_state` 生成 `memory.json`（`{title,content,chapter}`），写后提取→写前核对→UI 增删改→注入；复用已是 zustand/web 工作台 |
| **P0-2** | **"已发生不重复/已确认不矛盾"的生成前校验** | 生成前拉 `memory-overview` + 待构建队列，把记忆当硬约束 | 我方有 gate 五判据 + 考据卡禁写，但那是**规则约束**，不是"对已发生事实的去重" | 在 `pipeline.py --stage write` 前加 memory 核对步，输出"本章禁重复/禁矛盾清单" |
| **P0-3** | **记忆的用户可掌控性（增删改、AI 按确认版本写）** | 逐章/全书双视图 + 卡片编辑 + 开关 | 我方档案由 agent 生成、用户只能看，改动无入口 | 工作台加「记忆」tab：列表/编辑/删除/开关，落 `memory.json`，与 `{prev}` 注入打通 |
| **P1-4** | **大规模生成模板矩阵**（笔灵 272 个，含取名/世界观/情节/设定/仿写/检测等） | NEXT_DATA 实证 9 类 272 模板，`sign`+`id`+人气 | 我方有 6 张任务卡 + 创作工具箱（对白排练/伏笔时间卡/剧情破局等），功能形似但**没有可检索的模板库与分类 UI** | 把我方工具箱条目做成 `templates.json`（分类/sign/描述），工作台加分类 tab + 搜索 + 人气排序 |
| **P1-5** | **章节记忆待构建队列 + 异步补建** | `chapter-memory-wait-build` GET + `memory_status` 过滤，老书可补建 | 我方档案员只对新章跑，老章需手动 | 加 `memory --backfill` 与待构建状态字段，可视化进度 |
| **P1-6** | **大纲拆分（split-outline）与卷-章三级结构的可视化** | 笔灵卷/章/大纲 API 完备；马良三级大纲 + 章纲页签 | 我方有全局大纲/卷纲/章纲文本，**无卷-章 CRUD 的 Web UI**（工作台主要做写作） | 工作台左栏做卷/章树（可拖拽排序），对接 split-outline 思路做"章纲→章节" |
| **P2-7** | **付费墙的精细化**（可本地算的免费、要语料/第三方的收费） | 马良把文风扫描/极速检测免费，六维基准对比/深度检测订阅；笔灵记忆 Pro 化 | 我方无商业化分层（B43 待细化） | B43 落地时按"确定性本地功能免费、语义/大语料收费"定档 |
| **P2-8** | **埋点与设备风控**（visit-from / track / 设备指纹 / sa.gif keepalive） | `_app` 完整埋点链路 | 无 | 卖服务时按需加，非当前主线 |
| **P2-9** | **分享/导出/多格式**（chapter-export、qiniu 下载凭证） | 笔灵导出走服务端 + 七牛 | 我方报告页 HTML 可打印，正文 md 落盘 | 若做 SaaS 再加 |

---

## ⑥ 待拍板（需要 lead / 出资人决策，本任务不擅自定）

1. **全局记忆是否做成 Pro 付费墙**：笔灵把它锁在会员后。我方 B43 要卖服务，但出资人此前强调"免费模型也够"——记忆功能免费还是收费，需拍板。
2. **记忆条目的粒度**：笔灵按"剧情转折+人物变化"混合成 `{title,content}` 一类；我方是否拆成「事实/转折/人物/伏笔」四类结构化（更接近马良故事档案），需定。
3. **记忆写入的权威源**：笔灵是"用户改后 AI 按你的版本写"；我方已有 `档案/` 是 agent 生成、文件即真源。两者冲突时以谁为准（用户 UI 编辑 vs 文件），需定同步规则。
4. **是否复用笔灵的 272 模板分类体系**作为我方工具箱的分类骨架，还是沿用马良六任务卡 + 创作工具箱的自有分类。

---

## ⑦ 侦察局限与跳过项（按"3 次解决不了就跳过"纪律）

- **API 请求体细节未完全还原**：axios 封装 `n.ZP` 的请求在运行时由拦截器组装，`build-chat` / `chapter-memory` 的完整 prompt 模板（system/user 拼装）**在静态 bundle 中看不到**。三次尝试（关键词扫、上下文扫、craft js_app_map）均只拿到端点与参数名，未拿到 prompt 原文 → 跳过，报告中只写可证实部分。
- **记忆增删改的后端字段语义**（如 `memory_status` 的枚举值）静态不可见 → 只列字段名。
- **未验证生成实测**：未开通 Pro，无法真实触发"生成后自动提取记忆"的回写；报告中的工作流是 UI 文案 + API 命名的高置信推断，非端到端实测。
- **craft 静态分析局限**：`js_app_map` 的 endpoints 列表把 `.concat(prefix, path)` 拼装路径识别为 literal，漏掉拼接端点；已用解码后逐字扫描补全，但可能仍有运行期动态构造的端点遗漏。
- **只写了指定文件**：`_research_biling/` 与本报告；未动其它文件。浏览器截图落在 `browser-screenshots/`（browser 工具默认路径，非我方主动写入的源码目录）。

---

## 附：素材与中间产物索引

- `workbench/_research_biling/editor.html` — SSR 页面（含 `__NEXT_DATA__`）
- `workbench/_research_biling/next_data.json` — 272 模板配置
- `workbench/_research_biling/chunks/` + `css/` — 30 个下载文件
- `workbench/_research_biling/decoded/` — `\uXXXX` 解码后的 24 个 JS
- `workbench/_research_biling/editor_deep.txt` — 27 个 story-editor 端点上下文
- `workbench/_research_biling/editor_store.txt` — 状态/记忆字段上下文
- `workbench/_research_biling/api_full.txt` — 357 个路径字面量
- `workbench/_research_biling/ssr_ui_text.txt` — SSR UI 文本
- craft 证据：`ev_96d54d09...`（js_app_map 全量）、`ev_01e17280...`/`ev_bc2dc673...`/`ev_ca97bd...`（分页）
