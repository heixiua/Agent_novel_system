# Agent 职责与命名口径（2026-11-10 重定）

> 本文件是 `codex_api_call.py --agent` 白名单的唯一权威说明。
> 之前 `critic` 与 `setting_auditor` 共用一份 prompt、又被复用去生成世界观/回填规则，
> 一个名字干三件事，导致「6 个 agent」的口径混乱。现按职责拆清。

## 一、命名表（唯一职责，一个别名一件事）

| 别名 (`--agent`) | system prompt 文件 | 唯一职责 | 出现在哪条流水线 |
| --- | --- | --- | --- |
| `creator` | `00_世界构建Agent.md` | 写**三版总纲候选**（在锁死世界观约束下） | 建书 `step_new` |
| `critic` | `00_设定审计Agent.md` | **评审**三版总纲（六维打分 + RECOMMEND） | 建书 `step_new` |
| `worldbuilder` | `00_世界观Agent.md` | **生成/规范化世界观设定.md**（生成模式） | 建书 `step_world_bible`（前置） |
| `router` | `01_路由规划Agent.md` | 卷纲(step_pick) / 章细纲(hermes step1) | 两条流水线都用 |
| `writer` | `03_正文执笔Agent.md` | 章正文（含续写/定向重写） | 写章 `hermes step2` |
| `polisher` | `05_文笔润色Agent.md` | 文笔润色 | 写章 `hermes step4` |
| `auditor` | `09_章节审计Agent.md` | 章节审计 / 追踪抽实体伏笔 | 写章 `hermes step6` |

### 兼容别名（保留，不删，避免旧脚本崩；新代码不用）
| 旧别名 | 映射到 | 说明 |
| --- | --- | --- |
| `setting_auditor` | `critic` 的 prompt | 历史名。原用于「评审/规则回填/世界观生成」三处，现已拆分：评审→`critic`、世界观→`worldbuilder`、规则回填→纯本地逻辑（不再调模型） |

> 说明：**6 份 prompt / 7 个职责别名**（`router` 跨两条流水线复用，`polisher`/`auditor` 各管一步）。
> 「6 个 agent」指的是 6 份通用 system prompt，不是 6 个互不重叠的调用点。

## 二、两条流水线（世界观上游之后的新顺序）

### 建书 `outline_pipeline.py`（世界观在最前）
```
init-book（book.json：题材/主角/点子/问卷）
  │
  ├─【世界观阶段·上游】二选一，都只依赖 book.json / 外部 md，不依赖总纲：
  │    A 导入模式：importWorldBook --file <外部md>  → 规范化写 世界观设定.md（锁死）
  │    B 生成模式：autoWorldBible → worldbuilder 从 book.json 生成 世界观设定.md
  │
  ├─ step_new：creator ×3 写三版总纲（prompt 注入「锁死世界观」全文 + 主角名）
  │            critic 评审打分 → RECOMMEND
  ├─ step_pick：采用 → 总纲定稿 + router 卷纲 + rules.json 回填（纯本地/LLM兜底）
  │            ★ 不再生成世界观（已在最上游就位）
  └─ phase=picked，可写章
```

### 写章 `hermes_pipeline.py`（六步，3 步调模型）
```
step1 router 细纲 → step2 writer 正文 → step3 质检(纯代码 world_check)
→ step4 polisher 润色 → step5 归档(文件+facts/chroma，纯代码)
→ step6 auditor 追踪(抽实体/伏笔) + 导演台排片对账
```

**关键不变量**：
- 写正文时世界观来自 `书库/<书>/01_大纲与规划/世界观设定.md`（`bc.load_worldview`），
  `book_profile` 从它抽设定注入所有 agent 的 system prompt。
- 世界观是**上层约束**，总纲/卷纲/正文都在它框定的规则内生成，禁止改写【固定锁死】部分。
- 世界观来源与系统解耦：调研 agent / 作家 / 用户手写 md / 系统自动生成，四种都行。
  **「上游」只规定顺序，不规定谁产出。**

## 三、世界观阶段两种模式
| 模式 | 触发 | 输入 | 产物 |
| --- | --- | --- | --- |
| 导入 | `import-world-book --book X --file path.md` | 外部 WorldBook（含【固定锁死设定】） | 规范化七段 `世界观设定.md`，保留锁死标注 |
| 生成 | `auto-world-bible --book X` | `book.json` 的点子+题材+问卷 | 七段 `世界观设定.md`（worldbuilder 生成） |

幂等：`世界观设定.md` 已存在且完整时，两种模式默认都跳过（不覆盖）；`--force` 才重写。
