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

## 4. 顺带修掉的隐藏 bug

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
