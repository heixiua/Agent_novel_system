# 多 Agent 分工与降级链策略（2026-11-08）

> 本文是**设计约定**，不是自动生成的配置。
> `codex_api_config.yaml` 含 API key，被 `.gitignore` 排除，不进版本库；
> 换机器时按本文重建链配置即可。

## 1. 两套流程，六个 Agent

用户明确保留「建书一套、写章一套」的分离结构，不合并成一条流水线。

| 阶段 | 入口脚本 | 用到的 Agent |
|---|---|---|
| **建书**（点子 → 总纲 PK → 评审 → 人工裁决 → 卷纲） | `outline_pipeline.py` | `creator`、`setting_auditor`、`router` |
| **写章**（细纲 → 正文 → 质检 → 润色 → 归档 → 追踪） | `hermes_pipeline.py` | `router`、`writer`、`polisher`、`auditor` |

各 Agent 的身份定义在 `codex_config/` 下独立文件里，由 `codex_api_call.py`
的 `agent_name_map` 映射为 system prompt。

**已知取舍**：建书阶段的 `setting_auditor`（设定审计）只在建书时跑一次，
写第 N 章时不会重新审计设定是否漂移。这是分离结构的固有代价。

## 2. 六条降级链：首位分散到三个 agnes 账号

用户决策：不要让所有 Agent 都打同一个账号，避免短时间请求过密触发限流。
`agnes1` / `agnes2` / `agnes3` 是**三个不同账号**（模型名相同，都是 agnes-3.0-flash）。

| Agent | 链首 | 第 2 位 | 理由 |
|---|---|---|---|
| `creator` | agnes1 | agnes2 | 建书·创意 |
| `polisher` | agnes1 | agnes3 | 写章·润色 |
| `router` | agnes2 | agnes1 | 写章·细纲 |
| `setting_auditor` | agnes2 | **amd_glm53** | 建书·设定审计，判定需要推理模型 |
| `writer` | agnes3 | agnes1 | 写章·正文 |
| `auditor` | agnes3 | **amd_glm53** | 写章·章节审计 |

首位分布：agnes1 ×2、agnes2 ×2、agnes3 ×2。
每条链共 9 级、无重复；首位失败会降到另一个账号，不会立刻重试同账号。
所有 provider `timeout: 600`（GLM 推理模型写长文需要，见下方实测）。

### 关于 amd_glm53 是推理模型（实测 2026-11-08）

同一个 800 字细纲任务：

| provider | 耗时 | 推理 tok | 正文 |
|---|---|---|---|
| agnes2 | 15 秒 | 0 | 1410 字 |
| amd_ds_v4flash | 66 秒 | 0 | 1800 字 |
| amd_glm53 | 157 秒 | **3014** | 885 字 |

GLM-5.3-Flash 先输出 `reasoning_tokens` 再输出正文，`max_tokens` 是
「推理+正文」的总预算，因此不适合放在写作类链首。但**判定类**需要思考，
所以保留在第 2 位。

## 3. 并行建书：只并行「无依赖」的任务

### 调研结论（重要，修正了早先的建议）

用 Keenable 调研了 4 个成熟开源项目，读 README 原文：

| 项目 | Agent 数 | 编排方式 | 是否并行建书 |
|---|---|---|---|
| [ainovel-cli](https://github.com/voocel/ainovel-cli) | 3 Worker + Arbiter | 确定性 Engine 串行调度 | ❌ 明确拒绝复杂编排 |
| [NovelForge](https://github.com/xiehuanyi/NovelForge) | 6 | Orchestrator 串行 Pipeline | ❌ 并列为 Pipeline 模式 |
| [AI_NovelWriter](https://github.com/ATboy-web/AI_NovelWriter) | 5 | PlotDesigner→WorldBuilder→Writer→Reviewer→Editor 串行 | ❌ |
| [NovelClaw](https://github.com/iLearn-Lab/NovelClaw) | 多 agent | 主工作区串行，MultiAgent 只是「可选快速构思」 | ❌ |

**没有一个做 world / character / plot 三路并行。** 原因一致：建书三块有强
依赖（人物要服从世界观、大纲要服从人物），并行会产生互相矛盾的设定。
NovelForge 的 Q&A 明确写了选 Orchestrator 而非去中心化，因为「小说写作是
流水线任务」。

因此**不学**「三路并行建书」。真正能安全并行的是：

### 我们的并行点：三版总纲 PK

`step_new` 里 A/B/C 三个角度彼此完全独立，改为 `ThreadPoolExecutor` 并发：

- 候选 A → agnes1，B → agnes2，C → agnes3（各用独立账号，既防限流又带来风格差异）
- 通过 `codex_api_call.py --provider <key>` 把指定 provider 提到该次调用链首
  （`force_first` 参数），其余 8 级降级链保持不变
- 保留 `safe_io.read_verified` 断点跳过 + 原子写：中断只留 `.part`，不污染正式文件
- 部分失败时汇总所有错误再抛，不静默吞掉

实测（`_并行测试` 临时书）：A→C→B 乱序完成、各落不同账号、三份产物
3800–4300 字齐全，评审报告正常生成。

## 4. 第二轮深挖：三个值得学的项目（2026-11-08）

用户要求深挖 ainovel-cli / Chinese-Long-Form-Architect / oh-story。
读 README 全文后，结论：**我们现有的 6-agent + facts + Chroma 架构已经覆盖了
它们 80% 的核心机制**，但有 3 个具体点可以直接抄，且其中 2 个直指你最早说的
「开头结尾高度相似 + 大量重复」。

### 4.1 ainovel-cli —— 卷弧双层「指南针 + 视野」滚动规划

核心不是多 agent，而是**确定性外壳 + 语义层自主**：
- Engine 按「事实层决策表」派发 Worker，**零 LLM 开销**决定下一步；只有边界清晰的
  判断（选规划师、干预分诊、僵局出路）才咨询 Arbiter，且每次裁定落盘可回放。
- **指南针（Compass）**：只记「终局方向 + 活跃长线 + 规模估计」，不是一次规划
  全部章节。当前卷写完后，Architect 才展开下一卷——远期规划不空洞。
- 三级摘要（卷/弧/章）+ 相关章节智能推荐（从伏笔、角色出场、状态变化、关系
  四维度反查历史章，推荐 Writer 按需回读）。
- **写前固定循环**：`novel_context → read_chapter（回读前文找语气节奏）→
  plan_chapter → draft_chapter → check_consistency → commit_chapter`。
- 第 5 维评审细分：描写质感 / 叙事手法 / 对话区分度 / 用词质量 / 情感打动力，
  每项必须引用原文举证。

**可借鉴**：
1. 我们的「一次性写满 1-5 章、第 6 章才接上」本身就是 no-plan 的代价。
   应引入「卷弧骨架 + 指南针」，让细纲按弧展开而非一次铺满。
2. **`read_chapter` 回读前文**这个点很关键——我们写第 N 章只喂细纲 + 精简
   上下文，不回读上一章正文，所以每章开头都从同一套「感官锚点」起手，造成
   「开头高度相似」。给 writer 喂「上一章末 3 段 + 本章首句衔接要求」能直接破这个。
3. 7 维评审里「节奏」维度可补一条：**相邻章结构不雷同**（反例见我们 ch3 vs ch4
   的 Jaccard 0.85）。

### 4.2 Chinese-Long-Form-Architect —— 「作者真相 / 读者已知 / 角色认知」三态分离

它的看家本领是**知识拓扑**：把「故事事实」「角色当下知道什么」「读者已看到什么」
分开建模。最实用的例子：
> 角色第 3 章听到谣言但没亲历，第 8 章草稿写成「 firsthand 经历」——
> 只要记录过「获取来源」与「断言来源」，就能 flag 认知基础不匹配。

**可借鉴（直击「角色未卜先知 / 伏笔提前写破」）**：
- 我们已有 `foreshadows` 表，但只记埋/收，没有「已揭示给读者」与「作者真相未揭」
  两态。对照 oh-story 的 `读者已知.md` / `作者真相.md` 双时间线，给伏笔增加
  `revealed_to_reader` 布尔 + `known_by` 角色列表，writer 上下文只带「本章角色
  应知的」那部分，避免未揭示伏笔被提前写破。
- 这是低成本增量：在 `tracking_system.py` 的 foreshadows 表加两列即可，不推翻架构。

### 4.3 oh-story —— 「去 AI 味」是确定性 lint，而且直接戳中我们的病灶

oh-story 的 `story-deslop` 是**逐条匹配已知句式模板**的本地 lint，8 条命中里
7 条 blocking，典型包括：
- `em-dash`（破折号泛滥：「不是巧合，而是…」）
- `not-is-comparison`（「不是 A，而是 B」句式）
- `negation-parade`（「没有犹豫，没有生涩」堆否定）
- `voice-contrast`（「声音不大，却…」）
- `cliche-density-tic`（「仿佛 一丝 深吸一口气 缓缓 微微」复读）

**这直接对应我们第 1-5 章的病灶**：
- 我们 `03_正文执笔Agent.md` 里**明确要求**「每段必须绑定糖纸/伤疤/豆浆/稳定剂」
  「延续全文统一意象链条」——这就是「打卡式重复」的指令来源。模型照做，于是
  每章开头都用同一套道具起手，结尾都回扣同一组意象。
- 我们的 `style_rules.py` 已有 `IMAGERY_MAX_PER_CHAPTER=4`，但 prompt 里又强制
  复用，规则与指令打架。

**可借鉴 + 立即改**：
1. **去 AI 味 lint 化**：把我们的 `world_check` 的 punctuation/imagery 检查升级为
   确定句式模板（破折号密度、not-is 句式、否定堆砌），和 oh-story 一样 blocking。
2. **改写手 prompt**：删掉「每段必须绑定统一意象链条」这种强约束，改为
   「意象按需出现，单章上限 4，不强制复用」，并把「开篇从上一章场景直接继续、
   禁止重新开头」从软要求提为硬约束（我们 prompt 里其实有这句话，但被意象强制
   复用压过了，需重新排序优先级）。

### 4.4 一句话总结

| 项目 | 最该抄的点 | 对应我们现状 |
|---|---|---|
| ainovel-cli | read_chapter 回读前文找语气；卷弧滚动规划 | 第N章不回读→开头雷同；1-5章一次性铺满 |
| CLF-Architect | 作者真相/读者已知/角色认知 三态分离 | 伏笔只有埋/收，会提前写破 |
| oh-story | 去AI味=确定性句式lint；弱意象强制 | 意象强制复用→打卡式重复（我们的真病灶） |

我们架构不需要大改，补 3 个增量点即可。

## 5. 顺带修掉的隐藏 bug

`outline_pipeline.py` 一直用 `run_agent("setting_auditor", ...)`，但
`codex_api_call.py` 的 `--agent` 白名单里只有 `critic` —— argparse 直接报
`invalid choice`，**建书阶段的设定审计其实从来没真正跑通过**。
现在白名单与 `agent_name_map` 都补上了 `setting_auditor`（`critic` 作为别名保留）。

## 5. Keenable 联网搜索

- 全局能力由用户自建插件 `dsh-keenable-search` 提供，注册 Host 级工具
  `keenable_search` / `keenable_fetch`，所有会话、所有工作区可用。
- 项目内 `tool_scripts/web_search.py` 仍保留（供 Python 脚本直接 import，
  从 `D:/AI agent cache/dsh/.env` 读 key）。
- 两者读的是同一个 key，不冲突。
