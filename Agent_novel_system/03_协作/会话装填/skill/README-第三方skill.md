# 第三方 skill 来源与适配说明

这些 skill 来自开源项目，不是我们原创。取用时做了删减与改造。

## 一、来源

| 我们的位置 | 上游 | 协议 |
|---|---|---|
| `调研/writing-dna/` | [writing-dna-skill](https://github.com/larashero3-dotcom/writing-dna-skill) | MIT |
| `质检/less-ai-tone/` | 同上仓库的 `skills/lieflat-less-ai-tone/` | MIT |

协议原文见 `LICENSE-writing-dna-skill.txt`。

## 二、我们取了什么

### `调研/writing-dna/`（蒸馏工具）
- `SKILL.md` —— 六层蒸馏流程（L1 语言 / L2 结构 / L3-L5 认知 / L6 视觉）
- `templates/` —— 五份产出骨架（语言DNA / 文章结构模板 /
  写作视角与认知框架 / 视觉风格指南 / Writing-DNA）

**没取**：英文模板、`references/workflow.en.md`、`agents/openai.yaml`、
`examples/format-only/`（纯格式演示）。

### `质检/less-ai-tone/`（去 AI 味规则集）
- `SKILL.md` —— 11 条可定位规则，每条带**实测倍率**与**触发标记**

这是本项目取用它最主要的原因。我们原来的 `style_rules.py` 是**黑名单**
（列出禁用的词），新出现的 AI 腔抓不到。这套是**规则化 + 白名单保留**：
没有命中规则的句子逐字保留，不凭语感改。

## 三、必须叠加的前置约束

writing-dna 原生面向**非虚构**。直接喂小说会把原作剧情当叙事手法蒸馏进去，
导致后续写作融梗。用之前必须贴：

- `03_协作/参考资料/novel-agent-kit/01-prompts/P8-writing-dna前置约束.md`
  （强制区分剧情 vs 手法，补 L7-L10 四个网文维度）
- `03_协作/参考资料/novel-agent-kit/01-prompts/P9-DNA二次聚合.md`
  （把 DNA 转成我们体系的十节结构）

评估报告见 `novel-agent-kit/03-architecture/writing-dna-skill评估.md`。

## 四、六层 → 小说映射

| 上游层 | 小说对应 | 处理 |
|---|---|---|
| L1 表层语言 | 词频、句长、标点、节奏 | ✅ 直接用 |
| L2 文章结构 | 章内结构 | ⚠️ 转成「章内起承转合」，我们的 `archetype-beat` 已部分覆盖 |
| L3 选题逻辑 | 题材选择与切入点 | ✅ 改造后可用 |
| L4 素材策略 | 意象/考据/器物的使用方式 | ⚠️ 部分适用 |
| L5 认知框架 | 作者的价值观与反复命题 | ✅ 直接用 |
| L6 视觉风格 | 无 | ❌ 小说无配图，跳过 |
| L7-L10 | 节奏周期/伏笔系统/人物范式/反模式 | ➕ P8 已写，上游没有 |

## 五、一句话

> **L1+L5 直接用，L2/L3/L4 改造后用，L6 丢掉，L7-L10 用 P8 补。**
