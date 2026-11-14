# GitHub 小说创作项目与 Skill 调研报告

> 调研人：调研（Agent 队伍）
> 调研日期：2026-11-12
> 面向项目：《九曲锈河》多 Agent 小说生产线（D:\桌面\xdf\Agent novel）
> 调研目的：API 管线废弃后，为"真人 AI 队员协作写书"寻找可复用的开源工作流、skill/prompt 资源、长篇一致性方案与文风质检方法。

---

## 0. 一句话结论

**我们不需要再造轮子，只需要"搬家"**：本机跑的就是 DeepSeek Harness（DSH），生态里已经有**三套 DSH 原生的小说工作台插件**（oh-story-dsh / Openwrite / awesome-novel-agent），还有**一个专门蒸馏《龙族》文风的 skill**（longzu.skill，作者就是用 DSH + DeepSeek-V4.1-Flash 做出来的）。这三类东西组合起来，正好覆盖我们的 a/b/c/d 四条痛点，且都不需要我们自己维护 API 降级链。

**最优先的三件事**：
1. 用 `awesome-novel-agent` 或 `oh-story-dsh` 的 **9~14 个 skill** 当队员的"岗位说明书"（解决"队员全是小白"）；
2. 用 `longzu.skill` 替换/补强现有的 `00_对标锚点_龙族风格.md`（解决"对标龙族但写不像"）；
3. 用 `humanizer-zh` + `lengdu`（冷读）+ `story-deslop` 的 lint 脚本做三层文风质检（解决"去 AI 味"）。

---

## 1. 现状诊断（先明确我们卡在哪）

读过 `README.md`、`.trae/rules.md`（v4.0）、`01_代码/codex_config/` 下 8 个 Agent 提示词、`.trae/skills/` 下 3 个 SKILL.md 后，判断如下：

| 现状 | 问题 | 对应调研项 |
|---|---|---|
| 6 角色分工（Creator/Critic/Router/Writer/Auditor/Polisher）已写成 md 提示词，但依赖 `hermes_pipeline.py` 驱动 | API 管线废弃后，这些 prompt **没有"谁在什么时候读它"的机制**，队员不会主动加载 | a |
| `.trae/skills/` 3 个 skill 引用 `00_核心设定/`、`memory/`、`novel_writing.article_writer` 模块 | **这些路径/模块在本仓库不存在**（实际是 `01_当前主线_Hermes/worldbuilding_output/`），skill 一跑就报错 | b |
| 一致性靠 `tracking_system.py` + `memory_db/` + Chroma 向量库 | 写书的人变成 Agent 队员后，**没有人负责"读完一章就把状态写回去"**，追踪表会停更 | c |
| 文风质检靠 `style_audit_single.py` 打分 + `.trae/rules.md` 的模板句黑名单 | 黑名单是**清单式**的，只能抓已知句式；缺"结构层 AI 味"（总结腔、论证过满、拔高）的检查 | d |
| `00_对标锚点_龙族风格.md` 是**人写的定性分析**（群像/悲剧内核/情感冲击） | 有"该写什么"，没有"怎么量化验收"，也不含江南的句法层特征 | b/d |

**关键认知**：我们缺的不是 prompt 数量，是 ①技能的**加载机制**（谁在什么触发词下读哪份文件）②**状态回写责任**（章末必须落盘）③**可验收的量化标准**。

---

## 2. 总览：候选项目一览表

按对我们四条痛点的覆盖度排序。星数/许可/活跃度均取自 2026-11-12 GitHub 数据。

### 2.1 第一梯队：DSH 原生 / 可直接落地

| 项目 | ★ | 许可 | 最近更新 | 形态 | 一句话 | 解决 |
|---|---|---|---|---|---|---|
| [awesome-novel-agent](https://github.com/modoojunko/awesome-novel-agent) | 854 | AGPL-3.0（个人免费，商用需授权） | 2026-09-25 | 9 Agent + 11 Skill（**官方支持 dsh**） | 总指挥按状态文件派 8 个子 agent：卷纲→章纲→提示词→正文→Gate A-F 去 AI 味→归档更新设定 | a b c d |
| [oh-story-dsh](https://github.com/zenstory-ai/oh-story-dsh) | 666 | MIT | 2026-11-08 | DSH 插件，14 Skill + 7 Roles + 三栏工作台 | 打包 Oh Story 0.10.3，带 hooks 写前守卫（没细纲不许写正文） | a b c d |
| [Openwrite / dsh-Openwrite](https://github.com/LiPu-jpg/Openwrite) | 907 | Apache-2.0 | 2026-10-28 | DSH 插件，25 Skill + 90 个 `novel_*` 工具 | 人物/设定/大纲/伏笔存本地，标准审稿 DAG，六域评审 | a c d |
| [longzu.skill](https://github.com/Lacrimosa0917/longzu.skill) | 1 | MIT | 2026-11-10 | 单 Skill（SKILL.md + references/） | **《龙族》前三部 180 万字统计蒸馏**的文风规格书，9 个规则文件 | b d |
| [humanizer-zh](https://github.com/op7418/humanizer-zh) | — | MIT | 2026-09-23 | 单 Skill（31 检查点） | 中文去 AI 味编辑指导，A–F 六类格式问题清单 | d |
| [lengdu](https://github.com/asass-11/lengdu) | 43 | MIT | — | 单 Skill（Codex/dsh） | **冷读**：作者侧校准 + 全新读者首读，验"看懂/流畅/好看" | d |

### 2.2 第二梯队：架构可借鉴（不直接装）

| 项目 | ★ | 许可 | 形态 | 值得抄的地方 |
|---|---|---|---|---|
| [InkOS](https://github.com/Narcooo/inkos) | 11k | AGPL-3.0 | Node CLI/Studio，19 Skill | **权威状态（JSON）+ 可重建检索投影（SQLite FTS5）分离**；每章"语义工作集→规划→写作→状态投影→observation→原子提交"；伏笔用 Zod schema 校验（open/progressing/deferred/resolved） |
| [oh-story-claudecode](https://github.com/zenstory-ai/oh-story-claudecode) | 8.2k | MIT | 14 Skill（Claude Code 等） | **作者真相 / 读者已知 双时间线分离**，防角色未卜先知；`_tracking-state.json` 单一底账，追踪文件全由 state 重生成，手改会被 check 拒绝 |
| [AI_NovelGenerator](https://github.com/YILING0013/AI_NovelGenerator) | 6.4k | AGPL-3.0 | Python 桌面应用 | 雪花法逐级展开（核心创意→卷→弧→场景→章纲→正文），画布可改 AI 流程 |
| [chinese-novelist-skill](https://github.com/PenglongHuang/chinese-novelist-skill) | 4.8k | MIT | Skill | 三层问答立项 + 创作记忆 + 每章悬念钩子 + 自动校验 |
| [webnovel-writer](https://github.com/lingfengQAQ/webnovel-writer) | 7.8k | GPL-3.0 | Claude Code 插件 | 写章后多维审查 + 事实提交进状态库与 RAG，可查伏笔角色 |
| [AI-Novel-Writing-Assistant](https://github.com/ExplosiveCoderflome/AI-Novel-Writing-Assistant) | 3.4k | NOASSERTION | TS 应用 | 世界观 + 写法引擎 + RAG 的整本生产工作流 |
| [NousResearch/autonovel](https://github.com/NousResearch/autonovel) | 1.7k | — | Python 管线 | **改→评→留弃循环**：设定/人物/大纲/文风/canon 打分过阈值才进入下一章 |
| [neuro-book](https://github.com/notnotype/neuro-book) | 771 | — | 长篇 IDE | 时间线切面事件溯源推算世界状态；伏笔承诺账本；`llmlint` 规则查 AI 味 |
| [novel-creator-skill](https://github.com/leenbj/novel-creator-skill) | 703 | — | Skill | 每章**五步门禁**（记忆同步→一致性→风格校准→校稿→脚本），RAG 回读 + 知识图谱 |
| [story-skills](https://github.com/danjdewhurst/story-skills) | 376 | MIT | 24 Skill + CLI | 人物/伏笔/连续性写成带 frontmatter 的 Markdown，**CLI 像编译器查矛盾**（死人复出、兑现早于铺垫） |
| [awesome-story-skills](https://github.com/UnderleveledBuilder/awesome-story-skills) | — | — | **索引**（819 项目） | 全部候选的目录，按故事类型 + 创作方法双索引，附 `METHODS.md` 讲取舍与坑 |
| [RecurrentGPT](https://github.com/aiwaves-cn/RecurrentGPT) | 1k | — | 研究代码 | 用自然语言模拟 LSTM：写正文 + 下一段计划 + 改写短期记忆，摘要进长期记忆 |

> 完整索引建议直接看 `awesome-story-skills`：收录 819 个项目（335 skill/提示词、462 框架/应用、22 研究代码），元数据更新到 2026-11-02。

---

## 3. Top 推荐与落地映射

### 推荐一：awesome-novel-agent（最贴我们的队伍结构）

**为什么最贴**：它就是"一个总指挥 + 8 个专岗"的结构，和总控/作家/质检/打磨/Chief 几乎一一对应；而且**官方支持 dsh**，装法就是 `install.sh dsh` + `init.py --platform dsh`，产物落在项目 `.dsh/skills/`。

**它的 9 个 Agent**（可直接改成我们的岗位说明书）：

| 它的 Agent | 职责 | 映射到我们 |
|---|---|---|
| `novel-agent` | 总指挥，只调度和验证，不写内容 | 总控 |
| `volume-planner` | 卷纲：情绪走向 / 冲突阶梯 / 信息差 / 场景卡 | 总控 + Chief |
| `chapter-planner` | 章纲：继承卷纲，拆场景卡 | 作家（写前） |
| `prompt-crafter` | 组装 6 元素纯净提示词，注入反 AI 规则 | 总控 |
| `writer` | 按提示词写完整一章 | 作家 |
| `anti-ai` | **Gate A-F 管线**检测清除 AI 痕迹，量化评分定级 | 打磨 |
| `reader` | 10 维 60+ 细项深度评审 | 质检 |
| `updater` | 归档：更新角色状态、情绪弧线、钩子健康、卷边界 | 质检 + 总控 |
| `style-distiller` | 从样本提炼量化文风参数（句长/对话占比/形容词密度） | 打磨 |

**它解决的四个痛点**：
- a) **有现成的六阶段流水线**：`setup → outline → draft → anti-ai → review → archive`，用 `.agent/status.md` + `.agent/task/*.order` 文件做 agent 间通信（子 agent 完成后把 order 标 `status: DONE`，总指挥轮询推进）。这正是我们缺的"调度机制"。
- b) **11 个 SKILL.md 直接当岗位 prompt 用**，且 frontmatter 只留 `name`/`description`（dsh 认这两个）。
- c) **动态记忆分层**：`.dsh/memory/` 下 `volume-memory.md` / `chapter-memory.md` / `prompt-memory.md` / `writing-memory.md` 四层；高频规则自动晋升到 `knowledge/permanent-memory.md`。
- d) **anti-ai 是独立 agent + Gate A-F 管线**，不靠词表硬删。

**风险**：AGPL-3.0，README 写明"个人使用免费，商用需联系作者授权"。我们自用没问题，但要商业出版需注意。

---

### 推荐二：oh-story-dsh（工程最严，有硬门禁）

**为什么值得装**：它是唯一把**"写前守卫"做成 hook** 的——没写细纲就写正文，会被 `tools/pre-execute` 直接拒绝：

```
Oh Story 阻止写入第 21 章：未找到对应的 大纲/细纲_第021章*.md。先按 story-long-write 单章流程补建细纲再写正文。
```

对我们特别有用，因为 `.trae/rules.md` 里那些硬约束（七阶不可越级、黑名单词汇）现在是"写在文档里靠自觉"，装了之后可以变成**机器拒写**。

**核心可抄的三条设计**：
1. **文件系统当记忆**：`追踪/_tracking-state.json` 是唯一底账，`上下文.md` / `伏笔.md` / `角色状态/` / `时间线/` **全部由 state 重生成**，手改会被 check 拒绝 → 解决"追踪表停更/手改漂移"。
2. **作者真相 / 读者已知 双时间线**：`时间线/作者真相.md` 记未揭示的真相候选（标 E015），`读者已知.md` 只记读者看到的那句 → 防角色未卜先知、防伏笔写破。
3. **续写状态卡**（固定 7 栏、上限 12 KiB）：当前位置 / 长期约束 / 活跃伏笔（含埋章·回收章·优先级）/ 下一章承诺 / 连贯性风险。动笔前只挑本章用得上的状态给写手，不把整卡塞进 prompt。

**它的去 AI 味是 lint 不是玄学**：给行号 + 命中片段 + 改写方向，blocking 只限确定性句式/标点：
```
改前.md:7:20 [blocking] em-dash          —— 不是巧合，而是一
改前.md:7:22 [blocking] not-is-comparison 不是巧合，而是一种冥冥之中的注定
改前.md:11:1 [blocking] negation-parade   没有犹豫，没有生涩，
改前.md:19:3 [blocking] voice-contrast    声音不大，却
改前.md:3:1  [advisory] cliche-density-tic 仿佛 一丝 深吸一口气 缓缓 微微
```

> 注意：README 提到 DSH 会读 `~/.agents/skills`，同名时**优先用那里的副本**而不是插件自带版本。装之前要先检查本机有没有残留。

---

### 推荐三：longzu.skill（★ 最特殊，几乎量身定做）

**为什么这台机器上特别合适**：作者的示例输出就是用 **DeepSeek-V4.1-Flash-1017 + DeepSeek Harness** 生成的，和我们队员跑的是同一套模型；装法一行：`cp -r longzu ~/.dsh/skills/`。

**它是什么**：《龙族》前三部（180 万字）统计蒸馏出来的**文风规格书**，不是同人模板，不含原著正文。

**9 个规则文件**（每条都是"写法 + 验收"双段，可判对错）：

| 文件 | 内容 | 条数 |
|---|---|---|
| `style.md` | 整体风格六维度 | 30 |
| `voice.md` | 手感层 | 32 |
| `lexicon.md` | 词库：意象词/情绪词/动词的**每万字频次、段落平均长度、对白占比、共现率** | 约 100 词头 |
| `craft.md` | 细节层：段落与词句手艺 | 24 |
| `negative.md` | 负面清单：禁用词/句式/修辞/情节，**每条标实测次数** | — |
| `structure.md` | 情节结构 | 17 节 |
| `title.md` | 章节标题 | 19 条 |
| `flashback.md` | 插叙 | 25 条 |
| `tells.md` | **反机器味：盲测反推的破绽** | 26 条 |
| `humanizer.md` | 语言层清理（源自 humanizer-zh） | 31 模式 |

**直接补我们的短板**：现有 `00_对标锚点_龙族风格.md` 只有"群像/悲剧内核/情感冲击"这类定性层，`lexicon.md` 和 `tells.md` 补的正是**词法层和破绽层**——"这个词能不能放这里"变成可查的频次表。

**注意**：`references/passages/` 因版权删了原文；`humanizer.md` 特别提醒"短句独立成段、排比、破折号、四字词面"这些在《龙族》仿写里**要保留**，别被通用去 AI 味误杀。我们 `.trae/rules.md` 3.2 有"禁止短句堆叠（连续3句<20字需合并）"，与龙族文风有冲突，需要人工裁决。

---

### 推荐四：三层文风质检组合（解决 d）

现在我们的 `style_audit_single.py` + 黑名单只能抓已知句式。建议改成三层：

| 层 | 工具 | 抓什么 | 输出 |
|---|---|---|---|
| L1 确定性 lint | `oh-story-deslop` 的 `check-ai-patterns.js` / `check-degeneration.js` | em-dash 泛滥、`不是X而是Y`、否定排比、`声音不大，却`、陈词密度 | 行号 + blocking/advisory |
| L2 风格规则 | `longzu.skill` 的 `negative.md` + `tells.md` | 江南不会用的词/句式；盲测反推的机器破绽 | 逐条命中，带实测次数依据 |
| L3 冷读 | `lengdu` | **不继承作者上下文的新 Agent** 首读，只报"当下是否看懂、是否顺着读下去、是否想继续" | 读者报告，不含作者意图 |

L3 是现在完全缺失的一环：Polish 之后没人从"第一次读的人"角度验收。`lengdu` 的规矩很干净——**修改后必须换新的 Reader 复核，不得把校准报告/作者意图泄漏给 Reader**。

---

## 4. 长篇一致性管理：四种开源方案对比

| 方案 | 权威存储 | 检索 | 防矛盾机制 | 适合我们吗 |
|---|---|---|---|---|
| **InkOS** | `story/state/*.json`（Zod 校验） | SQLite FTS5/BM25 可重建投影 | 连续性审计员对照 state 查"角色记得没见过的事"；伏笔 schema 约束 status | 太重（Node 全栈），但**状态分层思想直接抄** |
| **oh-story-claudecode / dsh** | `追踪/_tracking-state.json` | 无向量库，全文件 | 追踪文件由 state 重生成，手改被拒；作者真相/读者已知分离 | ★ 最轻，纯 Markdown + 一个小脚本，**最适合我们** |
| **awesome-novel-agent** | `.dsh/memory/*.md` 四层 | 无 | 归档时 updater 扫钩子（未兑现/新埋/陈旧/集中收束风险）+ 节奏检查（高压>3章/平淡>2章告警） | ★ 适合，且与队伍结构匹配 |
| **tracking_system.py（现状）** | `tracking_db/` + `memory_db/` | Chroma + BGE | 人物/法宝/关系链/伏笔/地点 5 类表 | 已停更风险高；向量库对"精确查询某角色状态"是过度设计 |

**结论（c）**：**不要上向量库**。长篇一致性靠"单一权威 JSON + 从它重生成人类可读 Markdown"，查询用 grep 就够。向量语义检索只适合"找相似的旧段落"，不适合"查沈栀现在什么状态"。如果需要语义检索，InkOS 的做法是把它当**可重建的投影**，随时能扔。

---

## 5. 落地建议（分三步，可直接执行）

### 第 1 步：装 skill 骨架（1 天内）

```powershell
# 方式 A：awesome-novel-agent（推荐，9 Agent 结构最贴我们）
git clone https://github.com/modoojunko/awesome-novel-agent.git
cd awesome-novel-agent
./install.ps1 dsh                              # skill 本体 → ~/.dsh/skills/awesome-novel/
python tools/init.py "D:\桌面\xdf\Agent novel" --platform dsh   # 项目骨架 → .dsh/
```

```powershell
# 方式 B：longzu.skill（补文风，与 A 不冲突）
git clone https://github.com/Lacrimosa0917/longzu.skill.git
Copy-Item -Recurse longzu.skill\longzu "$env:USERPROFILE\.dsh\skills\"
```

装完检查：`.dsh/skills/` 下应该有 11 个 SKILL.md（9 agent + memory-recording + roleplay-sandbox），`~/.dsh/skills/longzu/SKILL.md` 存在。

### 第 2 步：改造现有资产（2~3 天，需人工拍板）

1. **`.trae/skills/` 三个旧 skill 要么修要么废**：它们的 `00_核心设定/`、`memory/`、`novel_writing.*` 路径在本仓库不存在。建议废弃 `article-writer`（与 writer agent 重复），保留 `style-guide` 的内容合并进新的文风 skill。
2. **把 `.trae/rules.md` 的硬约束变成可执行检查**：七阶跃迁、黑名单词汇（僵尸/鬼魂/系统/手机…）、主角代词必须"他"、字数 2500-3500 —— 这些都能写成 lint 规则。oh-story 的做法是 hook 拦截，我们至少先做"章末自检脚本"。
3. **`00_对标锚点_龙族风格.md` 扩写为"定性 + 定量"双段**：定性部分保留，把 `lexicon.md` 的频次表、`negative.md` 的禁用清单、`tells.md` 的破绽 26 条接进来。
4. **裁决一条冲突**：`.trae/rules.md` 3.2"禁止短句堆叠（连续3句<20字需合并）"与《龙族》标志性的短句节奏**直接矛盾**。这条要么标注"仅对话外适用"，要么删掉。

### 第 3 步：跑一章闭环验证（第 6 章）

用第 6 章做端到端验证，走完 `章纲 → 正文 → L1 lint → L2 风格规则 → L3 冷读 → 状态回写`，对比第 5 章定稿的打分（现状最好 8.4 分）。**验收标准**：L1 零 blocking、L2 命中可解释、L3 读者报告无"看不懂"项、追踪 JSON 的 `state_revision` +1。

---

## 6. 需要用户/总控拍板的 5 个问题

1. **要不要直接装插件，还是只抄 skill？** 装 `oh-story-dsh` 会带来三栏工作台和 hooks 拦截，改造我们现有目录结构；只抄 skill 则保留现有结构但要自己写调度。**建议：先只装 skill，不装工作台插件**，避免和现有 `01_当前主线_Hermes/` 结构打架。
2. **许可证**：`awesome-novel-agent` 是 AGPL-3.0 且注明了"商用需授权"。我们这本书是自用还是要商业出版？这决定能不能用。
3. **短句节奏冲突怎么裁**：`rules.md` 禁短句 vs《龙族》靠短句。建议按场景分——战斗/情绪高点放开，叙述段收紧。
4. **要不要保留 tracking_system.py**：建议降级为"只读导出工具"，权威改为单一 JSON + 从它重生成 Markdown，避免双写漂移。
5. **文风样本从哪来**：`longzu.skill` 的 `passages/` 删了原文。要么我们自己放《龙族》语料本地跑统计（版权风险自担），要么只用它的统计结论不补原文。

---

## 7. 附：数据来源

全部数据取自 2026-11-12 的 GitHub 页面与 raw README，星数为该时点值。

- [awesome-story-skills](https://github.com/UnderleveledBuilder/awesome-story-skills)（819 项目索引，元数据更新 2026-11-02）
- [InkOS](https://github.com/Narcooo/inkos) / [oh-story-claudecode](https://github.com/zenstory-ai/oh-story-claudecode) / [oh-story-dsh](https://github.com/zenstory-ai/oh-story-dsh) / [Openwrite](https://github.com/LiPu-jpg/Openwrite) / [awesome-novel-agent](https://github.com/modoojunko/awesome-novel-agent) / [longzu.skill](https://github.com/Lacrimosa0917/longzu.skill) / [humanizer-zh](https://github.com/op7418/humanizer-zh) / [lengdu](https://github.com/asass-11/lengdu)
- [AI_NovelGenerator](https://github.com/YILING0013/AI_NovelGenerator) / [chinese-novelist-skill](https://github.com/PenglongHuang/chinese-novelist-skill) / [webnovel-writer](https://github.com/lingfengQAQ/webnovel-writer) / [AI-Novel-Writing-Assistant](https://github.com/ExplosiveCoderflome/AI-Novel-Writing-Assistant) / [NousResearch/autonovel](https://github.com/NousResearch/autonovel) / [neuro-book](https://github.com/notnotype/neuro-book) / [novel-creator-skill](https://github.com/leenbj/novel-creator-skill) / [story-skills](https://github.com/danjdewhurst/story-skills) / [RecurrentGPT](https://github.com/aiwaves-cn/RecurrentGPT)


---

# 补充章节（2026-11-12 追加）

> 追加背景：用户拍板"只找开源且可商用的，不找授权类"，并追问"文风语料能否蒸馏，网文都是有套路的"。
> 本章回应用户两个新问题：Q2 许可重筛、Q5 语料蒸馏可行性。

---

## Q2 许可重筛：只留"明确可商用"的白名单

### 2.0 筛选口径（先说清标准）

用户要求：**明确可商用的宽松开源许可**。本章按四档判定：

| 档位 | 许可 | 判定 | 能否引入代码/文本 |
|---|---|---|---|
| A 可放心商用 | MIT / Apache-2.0 / BSD / ISC / CC0 | ✅ 白名单 | 可以 |
| B 弱传染，可商用但有义务 | MPL-2.0 / LGPL / EPL-1.0 | ⚠️ 有条件 | 改过的文件需同样开源 |
| C 强传染 / 商用受限 | AGPL-3.0 / GPL-3.0 | ❌ 降级 | **只借鉴思路，不引入代码** |
| D 无许可 / 非标准 | 无 License / NOASSERTION / CC-BY-NC | ❌ 禁用 | 不引入，仅作阅读参考 |

判定依据全部取自各仓库 LICENSE 文件或 README 声明、以及 `awesome-story-skills` 的 `catalog.json`（元数据 2026-11-02，含逐仓库 license 字段）。**凡仓库没写许可证的，一律按 D 档处理**——无许可证默认"保留所有权利"，商用有法律风险。

### 2.1 逐个核验结果

**原报告 Top 推荐落位**

| 项目 | 许可 | 档位 | 处置 |
|---|---|---|---|
| awesome-novel-agent | AGPL-3.0 + README 另注"商用需授权" | ❌ C+D | **只借鉴结构思路**（9 Agent 分工、order 文件调度、四层 memory、Gate A-F），代码与 skill 文本不入库 |
| oh-story-dsh | MIT | ✅ A | 可引入 |
| oh-story-claudecode | MIT | ✅ A | 可引入 |
| longzu.skill | MIT | ✅ A | 可引入（注意：不含原著正文） |
| humanizer-zh | MIT | ✅ A | 可引入 |
| lengdu | MIT | ✅ A | 可引入 |
| Openwrite（dsh 版） | Apache-2.0 | ✅ A | 可引入 |
| InkOS | AGPL-3.0 | ❌ C | 只借鉴：状态分层（权威 JSON + 可重建投影）、原子提交、伏笔 schema 状态机 |
| AI_NovelGenerator | AGPL-3.0 | ❌ C | 只借鉴：雪花法逐级展开 |
| webnovel-writer | GPL-3.0 | ❌ C | 只借鉴：写后多维审查 + 事实提交状态库 |
| neuro-book | AGPL-3.0 | ❌ C | 只借鉴：时间线切面事件溯源、伏笔承诺账本 |
| NovelForge | AGPL-3.0 | ❌ C | 只借鉴：JSON Schema 结构化生成 + @DSL 注入 |
| RecurrentGPT | GPL-3.0 | ❌ C | 只借鉴：自然语言 LSTM 式滚动记忆 |
| chinese-novelist-skill | MIT | ✅ A | 可引入 |
| 91Writing | MIT | ✅ A | 可引入（已归档，参考价值有限） |
| gpt-author | MIT | ✅ A | 可引入（2024 后未更新） |

**重筛中新发现的可商用项目（原报告未收或未评许可）**

| 项目 | ★ | 许可 | 档位 | 亮点 |
|---|---|---|---|---|
| [sumeru 须弥写作](https://github.com/xindoo/sumeru) | 218 | **MIT** | ✅ A | **8 Skill 全流程 + 确定性脚本兜底**：`plan-chapters.py` 算章节数、`validate-timeline.py` 机器校验时序倒流/年龄矛盾/区间重叠、`check-derivative.py` 查拆书原创性（与原文最长重合 ≤12 字）。**唯一把"时间线可验算"做进脚本的** |
| [ainovel-cli](https://github.com/voocel/ainovel-cli) | 2267 | **Apache-2.0** | ✅ A | 确定性引擎调度 Architect/Writer/Editor，七维评审，步骤级断点恢复 |
| [OpenFic](https://github.com/syrizelink/OpenFic) | 1267 | **Apache-2.0** | ✅ A | 人机协同 + 可自定义 Prompt/Agent/工作流，向量检索百万字 |
| [denova](https://github.com/alfredxw/denova) | 982 | **Apache-2.0** | ✅ A | 资料库按组给 Agent 供上下文，SubAgent 协作，定时续写/审阅 |
| [AI-automatically-generates-novels](https://github.com/wfcz10086/AI-automatically-generates-novels) | 967 | **Apache-2.0** | ✅ A | 每层发散 3 候选由程序选优；评审须引原句证据、程序扣分并自动返修 |
| [storyforge](https://github.com/yuanbw2025/storyforge) | 955 | **MIT** | ✅ A | 本地优先，**按需检索上下文并限定字段写回**（防状态污染） |
| [wordflowlab/novel-writer](https://github.com/wordflowlab/novel-writer) | 959 | **MIT** | ✅ A | Spec-Kit 七步法，情节/时间线/关系/世界观四类追踪 |
| [story-skills](https://github.com/danjdewhurst/story-skills) | 376 | MIT | ✅ A | 带 frontmatter 的 Markdown 状态 + CLI 查矛盾（死人复出、兑现早于铺垫） |
| [Novel-factory](https://github.com/YoRengzh/Novel-factory) | 11 | **Apache-2.0** | ✅ A | 角色/物品/势力三账本**须附正文引证校验**；伏笔排期状态机；26 项批末体检 |
| [dsh-novel-craft](https://github.com/shiyan688/dsh-novel-craft) | 11 | **MIT** | ✅ A | **口味校准**：作者逐段点赞/点踩，模型提炼几百字节偏好档案注入写稿 |
| [scriveno](https://github.com/hannsxpeter/scriveno) | 12 | **MIT** | ✅ A | 先建作者 Voice DNA，drafter 逐单元用该声音起草 |
| [plotrail](https://github.com/waylean/plotrail) | 12 | **MIT** | ✅ A | canon + 章节合同 + 写后连续性审稿 + 作者改稿偏好 |
| [deepseek-harness-novel-studio](https://github.com/qinpeizhan77/deepseek-harness-novel-studio) | 10 | **MIT** | ✅ A | DSH 插件；大纲/场景契约/人物状态/伏笔/禁写规则每轮注入；AI 变更先进待确认清单 |
| [xin-skills](https://github.com/oscar-wang-xin/xin-skills) | — | 未标 License（D 档，仅阅读） | ❌ D | **122 个文风锁定 skill**，含十维风格规范。价值极高但无许可证，**只能用作方法论参照，不能直接装** |

### 2.2 「可放心商用」白名单 Top 5（推荐落地顺序）

| # | 项目 | 许可 | 为什么排这个位次 |
|---|---|---|---|
| 1 | **oh-story-dsh / oh-story-claudecode** | MIT | 工程最严：写前 hook 硬拦截、追踪 JSON 单底账、作者真相/读者已知分离、去 AI 味 lint 给行号。MIT 无任何商用限制 |
| 2 | **sumeru 须弥写作** | MIT | **唯一时间线可机器验算的开源方案**（`validate-timeline.py` 查时序倒流/年龄矛盾/区间重叠），且拆书有原创性门禁（≤12 字重合）。8 Skill 全流程 + 确定性脚本兜底，正好补我们"靠模型心算容易错"的短板 |
| 3 | **longzu.skill** | MIT | 唯一针对《龙族》文风的量化规格书；统计结论可复用，不含原著正文 |
| 4 | **Openwrite（dsh 版）** | Apache-2.0 | 90 个 `novel_*` 工具 + 六域评审 DAG；Apache-2.0 含专利授权，商用最稳 |
| 5 | **storyforge / plotrail / deepseek-harness-novel-studio** | MIT | 三选一按需：storyforge 的"限定字段写回"、plotrail 的"章节合同"、dsh-novel-studio 的"禁写规则注入"，都是我们缺的机制 |

> 提示：`awesome-novel-agent`、`InkOS`、`AI_NovelGenerator`、`webnovel-writer`、`neuro-book` 虽然是原报告力荐的前几名，但**因 AGPL/GPL 全部降级为"只借鉴思路"**。这不影响它们的设计价值——我们抄的是"怎么做"，不抄"代码"。

### 2.3 一个容易踩的坑：AGPL 的传染边界

AGPL 的传染条件是「**分发**或**通过网络提供服务**」。自用写作（稿件不出售源码）通常不触发；但一旦把系统做成对外服务、或把 skill 文件随稿件一起交付，就需要整体开源。

**结论**：即便将来转商业，只要「系统内部自用 + 交付的是小说不是程序」这一边界不变，AGPL 风险可控。但既然用户已定"只找可商用的"，我们**按最保守口径执行**：AGPL 项目一行代码都不进仓库，只在 `03_调研/` 里记录思路。

---

## Q5 文风语料蒸馏：能蒸什么、不能蒸什么

### 5.1 直接回答：能蒸，而且网文的"套路"恰恰是最好蒸的部分

用户的直觉是对的：**网文是有套路的，套路就是可统计的结构**。文风蒸馏分两个层次，可蒸性完全不同：

| 层次 | 内容 | 可蒸性 | 说明 |
|---|---|---|---|
| **结构层（套路）** | 章节字数、对话占比、段长分布、句长分布、章末钩子类型、爽点密度、情绪曲线、视角切换频率 | ✅ **高度可蒸** | 纯机械统计，脚本即可，无需模型判断。这是"套路"的本体 |
| **词法层** | 意象词/情绪词/动词的每万字频次、对白占比、共现率、专属设定名词 | ✅ **可蒸** | 频次统计 + 人工筛选；longzu 的 `lexicon.md` 就是这么做的 |
| **句法层** | 句长节奏、标点习惯（省略号/破折号/顿号）、对话标签体系（"道："/"说："/裸对白） | ✅ **可蒸** | 正则 + 统计，xin-skills 的十维规范里有一半是这层 |
| **手艺层** | 留白、伏笔埋设时机、反派塑造手法、场景调度 | ⚠️ **半可蒸** | 需人工逐段通读后写成"写法 + 验收"双段规则；统计只能给线索 |
| **审美层** | 为什么这段好看、哪个比喻妙 | ❌ **不可蒸** | 无法量化成可执行指令，只能靠样本 + 冷读反馈逼近 |

**一句话**：套路（结构层 + 词法层 + 句法层）能蒸到 **80-90% 可用**；手艺层能蒸到"可执行的规则清单"；审美层蒸不出来，只能靠冷读验收。

### 5.2 可用的蒸馏工具与流程（全部 MIT/Apache，可商用）

| 工具 | 许可 | 提供什么 | 我们怎么用 |
|---|---|---|---|
| **longzu.skill 的构建方法** | MIT | **完整可复现的五步法**：①语料转 UTF-8 ②段落索引（用正文段落数组索引排除空行/标题行）③词频与密度统计（换算成"每万字频次"再横向对照）④规则化（每条写"写法 + 验收"双段）⑤按卷权重配额 | 这是**方法论模板**。它的关键设计：窗口取样 150–2000 字、人工读一遍判断能否支撑某条要点；统计撑不住的判断不写入；禁写"语言优美"这类无法验收的笼统词 |
| **sumeru 的 `sumeru-deconstruct`** | MIT | 机械统计脚本 `analyze-book.py`：章节字数、对话占比、段句长、章末钩子类型、视角、高频重复短语 + 十二维结构拆解（黄金三章、人物功能位、爽点密度、伏笔台账） | **直接装**。它的用例最完整，还有原创性门禁 `check-derivative.py` |
| **awesome-novel-agent 的 style-distiller** | AGPL ❌ | 从样本提炼量化文风参数（句长/对话占比/形容词密度），写主卡 + 分场景卡（dialogue/fight/group-scene） | **只借鉴"分场景风格卡"的思路**：不同场景用不同风格参数，避免全局一个风格 |
| **xin-skills 的十维规范** | 无许可 ❌ | 十维：叙事视角/句式特征/对话体系/叙事节奏/词汇修辞/情绪基调/章节钩子/环境描写/行文禁忌/开篇习惯 | **只借鉴维度划分**。这十个维度是很干净的检查清单，可以照着自己写一份 |
| **story-skills 的 frontmatter 状态** | MIT | 人物/伏笔/连续性写成带 frontmatter 的 Markdown | 可装，用于状态层 |

### 5.3 语料来源与许可（这是关键）

| 语料 | 许可状态 | 能否用于蒸馏 | 结论 |
|---|---|---|---|
| **我们自己的 1-5 章定稿**（约 1.5 万字） | ✅ 完全自有 | ✅ 可以 | **首选**。但量偏少，只能蒸出"这本书的基线"，不足以外推 |
| **《九曲锈河》后续自己写的章节** | ✅ 自有 | ✅ 可以 | 越写越准，**增量校准**是最优路径 |
| 《龙族》原著 | ❌ 版权归江南及出版方 | ❌ **不能直接用语料** | 只能参考 longzu.skill 已发布的**统计结论**（比例、频次、规则），不碰原文 |
| 开源可商用书库（公版名著：鲁迅、老舍、四大名著等） | ✅ 公有领域 | ✅ 可以 | 可蒸"中文叙事句法基线"，但**不是龙族味** |
| 网文平台正文 | ❌ 版权 | ❌ 不能 | 爬取即侵权 |
| CC0 / CC-BY 语料库 | ✅ 视具体协议 | ✅ 可以 | 需逐个核协议，多用于通用中文句法 |

**版权红线**：`longzu.skill` 之所以能合法分发，是因为它**删掉了全部逐字引文**，只保留"从语料统计出来的数字、比例和可执行规则"。这个做法我们可以照搬：**蒸出规则表，不存原文**。

### 5.4 推荐蒸馏流水线（落地版）

```
① 语料准备
   来源：自有定稿（1-5 章）+ 后续新章增量
   格式：UTF-8 Markdown，去空行、去标题行，正文每段后加空行
   校验：字数统计、U+FFFD 计数为 0（无乱码）、首尾完整

② 段落索引
   用「正文段落数组索引」定位（排除空行/书名行/标题行后的第 N 段）
   标题行单独存一张表（原始行号 + 标题文本），用于查某段属于哪章
   ⚠️ 不能靠行号，行号会漂移

③ 机械统计（脚本，零模型成本）
   - 每章字数、段长分布（中位数 + 分箱：1-20 / 21-50 / 51-100 / 100+）
   - 对话占比（含引号段 / 总段）、对话标签统计（道：/ 说：/ 无所指）
   - 句长分布、逗句比
   - 标点习惯（省略号、破折号、顿号、问号、叹号频次）
   - 意象词/情绪词/动词每万字频次
   - 章末钩子类型分类
   → 工具：sumeru 的 analyze-book.py、自己写 Python 脚本

④ 人工取样验证
   按段落索引切 150–2000 字窗口，人工读一遍，判断能否支撑某条规则
   不合适的窗口直接弃用（例如要"≥30 字实物描写"，结果选的窗口全是解释设定）

⑤ 规则化（关键一步）
   每条规则写成两段：
   【写法】可直接执行的指令，带具体数字或句式模板
   【验收】一条能判对错的检查条件
   统计撑不住的判断不写入；禁写"语言优美""氛围浓厚"这类无法验收的笼统词

⑥ 分场景风格卡（借鉴 awesome-novel-agent）
   不做一个全局风格，而是拆成：叙述段 / 对话段 / 战斗段 / 情绪高点段 / 章末钩子
   每张卡有自己的句长、对话占比、意象密度目标

⑦ 注入队员
   作家：写作前读「写法」段
   打磨：写作后按「验收」段逐条检查
   质检：把验收条件做成 lint 规则（可脚本化）

⑧ 冷读验收 + 增量校准
   每章定稿后跑 lengdu 冷读
   新章归档时重新统计一次，更新频次表（越写越贴合自己的实际笔法）
```

### 5.5 能蒸出什么 / 不能蒸出什么（明确边界）

**能蒸出（可直接落地为规则）**
- 句长分布与节奏曲线（"叙述段中位 28 字，情绪高点段中位 12 字"）
- 对话占比与标签体系（"对白占 45%，用'道：'不用'说：'"）
- 段长分箱（"1-20 字段占 35%，超 100 字段不超过 8%"）
- 意象词频次表（"锈、甜、钝、铁锈味每万字 X 次"）
- 章末钩子类型分布（"悬念型 40%、动作中断型 30%"）
- 套路结构模板（"每章：平→小波动→爆点→收钩"）
- 禁写清单（"这个词全书 0 次，所以这里不能用"）
- 情绪曲线模板（每卷的情绪走向配比）

**不能蒸出（不要指望）**
- **为什么好看**——审美判断无法量化
- **哪个比喻是妙的**——只能靠人读
- **人物弧线的内在逻辑**——属手艺层，需人工设计
- **跨作品的"龙族味"本质**——longzu 自己也承认"只能用数据去分析那些感性的东西，试着去拼凑"
- **一次蒸完永久有效**——文风会漂移，必须增量校准

### 5.6 针对《九曲锈河》的建议

1. **先蒸自己，不蒸龙族**：用 1-5 章定稿跑一遍统计，得到"本书当前基线"。这份基线没有版权问题，且是最准的参照。
2. **借用 longzu 的结论做"偏离检测"**：不复制其规则，而是把"龙族式节奏"当作参照系——比如龙族战斗段短句密度高，我们对比自己是不是偏长。这是**方法论借用**，不是语料借用。
3. **套路层直接用 sumeru**：它的 `analyze-book.py` 能一次性输出章节字数、对话占比、段句长、章末钩子类型，MIT 可商用，装上就能用。
4. **分场景卡优先做"战斗段"**：`rules.md` 已定为"战斗/情绪高点放开短句"，那战斗段就该有自己的句长和密度目标，而不是全书一个标准。
5. **把验收条件脚本化**：规则写了不检查等于没写。至少把"段长超 150 字""连续 3 句 <20 字""模板句黑名单"做成可跑的 lint。

---

## 补充章节数据来源

- 许可字段：[awesome-story-skills `catalog.json`](https://github.com/UnderleveledBuilder/awesome-story-skills/blob/main/catalog.json)（元数据 2026-11-02，含逐仓库 license 与 stars），及各仓库 LICENSE/README 原文
- 蒸馏方法：[longzu.skill README 构建方法五步](https://github.com/Lacrimosa0917/longzu.skill) / [sumeru README](https://github.com/xindoo/sumeru) / [awesome-novel-agent issue #84](https://github.com/modoojunko/awesome-novel-agent/issues/84)（1500 字样本蒸馏，核心参数与人工统计偏差 ≤15%）/ [xin-skills 十维规范](https://github.com/oscar-wang-xin/xin-skills)
