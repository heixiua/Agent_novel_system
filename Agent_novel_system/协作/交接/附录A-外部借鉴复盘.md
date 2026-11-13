# 附录 A · 外部项目 / skill 借鉴全景复盘

> **用户明确偏好**（已写进工作区记忆 `sum_67b773ecc289`）：
> 「做小说系统优先向成熟开源项目取经（点名 Awesome-Novel-Agent、StoryMemory Studio），反对自己死磕；因为自己已经踩过很多坑，要看别人怎么解的。」
>
> 所以这份复盘不是「我们看过什么」的流水账，而是**每个外部方案带来什么、为什么没整体采用、我们只取了哪一块**。
> 结论此前只存在于调优会话的对话与记忆里，磁盘上没有落盘；本附录是首次成文。

---

## A.1 小说系统 / 方法论类

### A.1.1 早期「取经三项目」：Awesome-Novel-Agent / NovelClaw / StoryMemory Studio

**证据**：git 提交 `8684327`（2026-11-09）「独立世界观阶段落地（取经 awesome-novel-agent/NovelClaw/StoryMemory）」、`1cc0d39`（2026-11-08）「第二轮深挖三项目 + 修『打卡式重复』真病灶」。

| 项目 | 我们取了什么 | 落点 |
|---|---|---|
| **Awesome-Novel-Agent** | 「世界观」应该是**独立于正文产线的上游阶段**，不是填完问卷顺手生成；立项表 → WorldBook → 总纲的先后顺序 | `调研/00-启动.md` 五阶段 A→E；`novel_save_outline(kind="worldbook")` |
| **NovelClaw** | 「弧」层（卷内再分弧，5 章一弧）解决「卷 100 章中段塌陷」；弧是小目标闭环 | `卷弧_第N卷.md`，弧标题带 `（第X-Y章）`；`outline_audit.py` 的弧对账 |
| **StoryMemory Studio** | 事实库 / 追踪表的分层思路；「打卡式重复」的病灶诊断（prompt 里写「每章至少 3 个意象」「强制复用」→ Writer 交差式打卡） | `style_rules.py` L108 的注释、`world_check.py` 意象打卡检查、`03_记忆库/facts.db` + `05_追踪库/` |

**为什么没有整体采用**：三者都是「自己造引擎」的路线（自带 Agent 集群、自己的 LLM 调用、自己的记忆库）。我们当时实测过这条路的代价——三版总纲并发全超时、单章 20 分钟。取的是**方法论与数据结构**，不是它们的运行时。

**`1cc0d39` 的关键结论**（写进了 `style_rules.py` 与 `world_check.py`）：
> 「第 1-5 章的『打卡式重复』『开头结尾相似』正是 prompt 里写着『每章至少 3 个意象』『强制复用』导致的。Writer 交差式打卡，不是模型不行，是规则把它逼成了打卡。」

这条结论后来在 2026-11-12 又以另一种形式复发（见附录 B 事故 12），值得接手团队留意：**同一个病灶会换皮出现**。

### A.1.2 lingfengQAQ/webnovel-writer v8（DSH Scriptor）

用户 2026-11-12 提出：「你去看看这个仓库，我觉得可以用它的来做小说工坊了」。

| 项 | 实测 |
|---|---|
| npm 名 | `@linfengqaqtat/dsh-scriptor@8.4.0` |
| 版本口径冲突 | README 写 8.2.2 / install.md 写 preview.6 / CHANGELOG 写 8.4.0 / **npm registry 8.4.0 → 以 npm 为准** |
| `engines.dsh` | `>=0.2.2-rc.1 <0.3.0-0`（本机 0.2.2-rc.1 满足） |
| `engines.node` | `>=24.9.0`（系统 Node v26.13.0，DSH 内置 v24.21.0） |
| 协议 | GPL-3.0-only |
| 平台 | **web-only**，需另起独立 web profile |
| 架构 | 主控会话 + subagent（与我们「松散隔离多会话」相反） |
| 书格式 | 与我们的 `内容/书库/<书名>/` **不兼容**，无迁移路径 |

**结论：没有采用，也建议不要用它替换本项目。**
理由：① 它是另一套运行时，接进来等于把我们已验证的「插件不调模型」架构推翻；② 书格式不兼容，现有 6 卷 120 弧 + 2 章正文要重做；③ 主控+subagent 正是我们实测会超时的紧耦合链路；④ GPL-3.0 与本项目现状的协议关系未评估。
**只建议平行试用**（单独 profile、单独端口 6104、不迁移数据）取它的 UI/交互灵感，不做替换。

若将来真要试（用户明确要求才做）：
```bash
dsh --profile scriptor --from-default-profile web --dump-config
dsh plugin --profile scriptor add @linfengqaqtat/dsh-scriptor@8.4.0
dsh --profile scriptor --host 127.0.0.1 --port 6104 --no-open
```

### A.1.3 本机 BGE 嵌入模型（环境备注，非选型）

工作区记忆：`D:\AI agent cache\dsh\models\bge-base-zh-v1.5`（base 版）；旧 `memory_api.py` 硬编码 `bge-small-zh-v1.5` 路径需改指。
**但 `memory_api.py` 已在架构纠偏中删除**，Chroma/BGE 记忆检索整条链路不再是当前架构的一部分。这条只是环境事实，接手时别误以为还要接向量库。

---

## A.2 第三方 skill 类

### A.2.1 writing-dna-skill（larashero3-dotcom，MIT）

**协议原文**：`协作/会话装填/skill/LICENSE-writing-dna-skill.txt`
**适配说明**：`协作/会话装填/skill/README-第三方skill.md`
**评估报告**：`协作/参考资料/novel-agent-kit/03-architecture/writing-dna-skill评估.md`

| 取了什么 | 没取什么 |
|---|---|
| `调研/writing-dna/SKILL.md`：L1–L6 六层蒸馏流程 | 英文模板 |
| `templates/` 5 份产出骨架（语言DNA / 文章结构模板 / 写作视角与认知框架 / 视觉风格指南 / Writing-DNA） | `references/workflow.en.md` |
| `质检/less-ai-tone/SKILL.md`：**11 条可定位规则，每条带人类/AI 实测倍率与触发标记** | `agents/openai.yaml` |
| | `examples/format-only/`（纯格式演示） |

**为什么取它**：我们原来的 `style_rules.py` 是**黑名单**（列禁用词），新出现的 AI 腔抓不到。这套是**规则化 + 白名单保留**——没命中规则的句子逐字保留，不凭语感改。这条「只报告不改写 / 改写要守住信息守恒」的原则后来成了 `ai_tone_check.py` 的设计基础。

**致命短板（必须修补，否则一定融梗）**：
它原生面向**非虚构**（公文、专栏、评论），喂小说文本时会把原作的**剧情、桥段、设定、人物关系**一起蒸馏进规则文档，把剧情当成叙事手法。后续写作直接融梗、撞名、复刻名场面。
另外六层模型缺网文核心维度（节奏周期 / 伏笔体系 / 人物范式 / 爽点冲突）、无输出校验层、样本门槛 ≥20 篇。

**我们的三层修补**：
1. `P8-writing-dna前置约束.md`（`协作/参考资料/novel-agent-kit/01-prompts/`）——强制区分「剧情内容」与「叙事手法」，补 L7–L10 四个网文维度，要求输出分「可复用叙事规则」与「被过滤的原作剧情素材」两块
2. `P9-DNA二次聚合.md`——把 DNA 转成我们体系的十节结构
3. `02-工作流.md` 里写死「只装在调研会话、必须同时装 P8/P9、人工过滤剧情杂质不可省」

**两条蒸馏路线互斥**（接手别同时装）：

| | 路线 1 · 机制蒸馏（默认） | 路线 2 · 脚手架 |
|---|---|---|
| skill | `narrative-engine.md`（＋按需 `lexical-voice` / `archetype-beat`） | `writing-dna/SKILL.md` + templates |
| 产出 | 十节结构 | L1–L6 → P9 转十节 |
| 适合 | 拆网文/类型小说、已有熟悉作者 | ≥20 篇语料、快速批量试多个作者 |
| 本书用了 | ✅ 阶段 C 走这条（三本对标 + 十节范式） | ❌ 没用 |

同时装会给出两套互相打架的产出格式，调研阶段踩过「三份文档各写一遍」的坑。`writing-dna/SKILL.md` 单件 14.3KB，是全套最大的一份，别预先全装。

**六层 → 小说映射**（`README-第三方skill.md` §四）：
> L1+L5 直接用，L2/L3/L4 改造后用，L6 丢掉（小说无配图），L7–L10 用 P8 补。

### A.2.2 less-ai-tone 为什么挂「打磨」而不是「质检」

`skill/质检/less-ai-tone/SKILL.md` 路径虽在 `质检/` 目录下，但**加载方是打磨会话**：

| 会话 | 装不装 | 原因 |
|---|---|---|
| 质检 | ❌ **不装** | 该 skill 自我定位是「**识别并改写**写作中的 AI 痕迹 / 成稿清理」，而质检硬边界是「只出报告，一句都不改」——直接指令冲突。AI 腔 11 条已由 `novel_check` 的 `ai_tone_check` 代码化，质检只需把报告写进去 |
| 打磨 | ✅ **必装** | 打磨本来就要做表达层改写，与 skill 定位一致 |

`00-总索引.md` 的目录树把 `less-ai-tone` 列在 `质检\` 下，属于**路径归类与加载纪律冲突**，以各 `00-启动.md` 为准（见主文档 §3.4）。

### A.2.3 novel-agent-kit（协作/参考资料/，本项目自建资产包）

| 内容 | 作用 |
|---|---|
| `01-prompts/P1–P9` | P1 切片蒸馏 / P2 范式聚合 / P3 校验器 / P4 项目总约束 / P5–P7 三套 DSH 会话 Prompt / P8 writing-dna 前置约束 / P9 DNA 二次聚合 |
| `02-skills/00-README.md` | 每个 skill 加载到哪、是否可绑书、优先级 |
| `03-architecture/架构纠偏说明.md` | **本项目最重要的定位文档**：从「独立小说系统」纠偏到「Harness 资产工作台」，包含「拒绝紧耦合串行多 Agent / 保留松散隔离多会话」「三层存储」「记忆写入拦截」 |
| `03-architecture/writing-dna-skill评估.md` | 见 A.2.1 |
| `03-architecture/资产目录结构.md` | **旧规范**（`novel_workspace/books/<book_id>/` + `style_skill/`），与现在 `内容/书库/<书名>/` 不同，只作历史参考 |

`README.md` §五三条硬性红线至今有效：
1. 单本书的设定/角色/伏笔/绑定风格绝不写全局记忆
2. 写作主线只允许一个作家 Agent，禁止自动链式流转
3. 一书一风格，范式互斥

安装优先级（`README.md` §三）：P0 `foreshadow-governor` + P1/P2；P1 `narrative-engine` + P5/P6/P7；P2 `pacing-governor` / `consistency-warden` / 三个 audit skill 建议 20 万字后再上；P3 架构文档只在改造项目时读。

### A.2.4 我们自研的 skill（非外来）

| 位置 | 清单 |
|---|---|
| `skill/调研/` | `narrative-engine.md`（默认）、`lexical-voice.md`、`archetype-beat.md`、`writing-dna/` |
| `skill/作家/` | `foreshadow-governor.md`、`outline-splitter.md`、`pacing-governor.md`（必装 3）＋条件装 `consistency-warden.md`（玄幻）、`character-consistency.md`（群像） |
| `skill/质检/` | `foreshadow-auditor.md`、`drift-detector.md`、`plot-hole-auditor.md`；`less-ai-tone/`（路径在此但归打磨） |
| `skill/风格范式/` | `chendong-narrative-style.md`（**只作十节格式参照，不是本书范式**）、`dual-engine-inward-suspense.md`（**本书唯一绑定**） |

`dual-engine-inward-suspense.md` 要点：一因二果（一个动作同时交付外向爽点 + 内向谜题）、前 3 行具体画面 ≤120 字、单章标准 2500–3000 / **藏拙期 2200–2800**、事件密度 ≥50%、单一意象 ≤5 次/章、不靠战力升级、字数不够加事件不加词藻。
**藏拙期变体**（2026-11-12 加）是关键：V1-A 前 5 章「不点破、不结算、无公开翻转」，物理上无法满足标准四段式「公开翻转 + 第三方在场」；不写这条变体，作家只能靠内心独白注水凑 2500 字（第 1 章因此重写 3 轮）。

---

## A.3 DSH 插件 / 跨会话通信类

> 背景：用户曾想解决「5 个独立会话之间怎么通信、怎么迁移到 bot 团队」。以下全部**调研过但未安装/未采用**（除 ds-bot 曾实测安装后放弃）。

| 项目 | 结论 | 为什么不采用 |
|---|---|---|
| **dsh-session-teams** | 未安装 | 要求 DSH `0.1.2-rc.1` web 版，**无 desktop 支持**；本机日常用 desktop profile |
| **dsh-agent-teams** | 未安装 | 有 desktop 支持，但 peer `^0.1.2-alpha.2` 与本机 `0.2.2-rc.1` semver 缺口，精确版本安装会告警 |
| **dsh-intercom** (`Sqhao-O/dsh-intercom`) | 未安装 | 独立会话对讲，方向对；但 peer `^0.1.0-rc.6` 不匹配，且缺 `@deepseek-ai/dsh-client-runtime` 依赖 |
| **Satulalala/DSBot-Desktop** | 未安装 | 是「QQ 桥接桌面控制台」，不是 DSH 插件，解决的是另一件事 |
| **Fei2411/DS-Bot / `ds-bot@0.3.2`** | **曾安装 → 实测放弃** | 见 A.4 |
| **dsh-session-share** | 未安装 | 能把 DSH 会话树导入成新 ID，但**不注册 bot**；导入后处于 idle，且用接收方 Harness 的模型/工具/工作区 |
| **dsh-backup** | 未安装 | 工作区级 ZIP，会话字节级精确恢复，但**仍然不注册 bot** |
| **dsh-session-export** | 未安装 | 只导出 Markdown/JSON，**不可续接** |
| **dsh-import-agents / dsh-chat-import** | 未安装 | 方向反了：外部 agent → DSH，不是经典会话 → Bot |
| **dsh-unified-context** | 调研过 | 无一键 classic→Bot 迁移能力 |
| **`@heixui/dsh-session-suite@0.3.0`** | 本项目作者自己发布（2026-11-05，MIT，`github.com/heixiua/dsh-session-suite`） | 功能：会话快照回滚（含工作区文件+会话记忆）、永久删除、导出分享、跨会话长期记忆与混合检索。**是工具不是写作架构**，与小说工坊不冲突但不解决会话通信 |
| **dsh-infinite-canvas@0.20.1** | 无关插件，仅记录踩坑 | media-studio 预设在 `cordis.patch.yml:160-161` 多插一行指向不存在的 `./list-agents`，删掉那两行即可（见附录 C） |

**结论**：**没有任何一个第三方插件能做到「经典 5 会话 → Bot 团队」的一键迁移。** 最稳的迁移方式是：靠本交接文档 + `协作/会话装填/` 下的启动指令与 skill 重新装填 bot，而不是搬会话记录。

**Agent Teams 内置能力也试过**：`list_agents()` 只返回 `lead`；`send_message("调研")` 报 `active teammate "调研" not found`。**手动打开的独立会话无法通过内置 team 工具互发消息**，跨会话只能靠 `@` 转交上下文或文件。这是当前架构的硬限制，接手团队别在这上面浪费时间。

---

## A.4 ds-bot 实测事故与「切换 bot 团队」的口径

### 定案（2026-11-12，工作区记忆 `mem_2af64c353d66`）

> **本机不采用 ds-bot 插件做小说工坊的多会话协作。** 继续用 5 个经典独立会话 + 文件真源，跨会话靠 `@` 转交上下文。

**实测经过**：
1. 用户装了 `ds-bot@0.3.2`（peer deps `*`，semver 无告警），创建了 5 个 bot 和群 `小说撰写`：`打磨-打磨大大` / `调研-调研大大` / `调优-总管大大` / `质检-审核大大` / `作家-作家大大`
2. 首次启用时 bot workspace 空白，但数据未丢（10 个经典会话完好）
3. 用户切回经典版 desktop、再切回 DS Bot：**会话与插件全部消失，只剩空白**
4. `bot/state.json` 在 `D:\AI agent cache\dsh\bot\state.json` 与 `C:\Users\Administrator\.dsh\bot\state.json` **两处都回滚**到「1 个 bot `Chief`、0 rooms、revision=2、workspaceId=1007468f-dd39-480c-baff-21688ca3b20e」
5. 用户结论：「算了，好像不稳定……说明这个插件本身就不够完善」
6. 经典 5 会话 ID、书库资产、3 个遗留会话（`session-fa306fab...` / `session-9c57b2e3...` / `session-422c5efc...`）**全部完好**

**根因判断**：DS Bot 与经典 desktop 使用不同的 `DSH_HOME` / workspace 视图，`bot/state.json` 在切换时被回滚；不是数据删除，是状态丢失。

### ⚠️ 与用户当前指令的关系（接手必读）

用户**现在**（本轮）明确说「我准备切换 bot 团队」。这与 `mem_2af64c353d66` 的「不采用 ds-bot」看起来冲突，实则不冲突：

- 历史定案针对的是「**ds-bot 插件**作为多会话协作方案」——实测不稳定，结论仍然成立
- 用户当前指令是「**切换 bot 团队**」这一新决策，可能是换一种 bot 方案、可能是新版插件、也可能就是接受风险再试
- **以用户当前指令为准**，不要拿历史记忆去否决用户
- 交接文档的责任是**如实记录风险**：切换前先备份 `bot/state.json` 两处 + 确认经典 5 会话和 `内容/书库/` 完好；切换后先验证 bot/群聊是否还在，再开始装填

### 切换时的具体风险清单

| 风险 | 缓解 |
|---|---|
| `bot/state.json` 回滚导致 bot/群聊消失 | 切换前复制两处 `state.json` 到工作区外备份 |
| bot 找不到经典会话的历史上下文 | 不搬会话记录，用本交接文档 + `协作/会话装填/` 重新装填 |
| 工作区视图不一致（空 workspace） | 显式确认 bot 指向 `D:\AI sandbox\dsh-sandbox\Agent_novel_system` |
| 每个 bot 只能写一本书 | 12 个工具全带 `book` 参数；并行多书时先建 `active_book.json`（见主文档 §5.2） |

---

## A.5 一句话总结

> 我们向外部取的全是**方法论与数据结构**（世界观上游、弧层、事实库分层、11 条 AI 腔规则、六层蒸馏脚手架），
> 没有引入任何**外部运行时**。
> 每一次「要不要直接用别人的系统」的评估，最后都回到同一条：
> **别人的引擎会重新带来我们已经花 115 个提交才摆脱的超时链路与上下文膨胀。**
