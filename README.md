# Agent Novel System · AI 批量小说生产系统

一套基于多 Agent 协作的自动化小说创作管线：世界观构建 → 细纲 → 正文 → 润色 → 审计 → 追踪 → 记忆，全流程闭环，支持批量生产多本书（每本独立书库）。

当前作品：**《九曲锈河》**（都市超能力题材，对标《龙族》文风）。

## 特性

- **多 Agent 协作**：Creator / Critic / Router / Writer / Auditor / Polisher 六角色分工，创作高温度、质检低温度。
- **6 级 API 降级链**：任一供应商故障自动切换，保障持续产出。
- **一致性追踪**：人物 / 法宝 / 关系链 / 伏笔 / 地点 5 类追踪表实时更新。
- **记忆系统**：SQLite 结构化事实 + Chroma 向量语义检索（BGE 中文嵌入）。
- **三层质检**：代码规则 → LLM 审计 → 追踪完整性检查。
- **一体化修复工具**：时序/伏笔、文风/感官、人设/场景，一个入参搞定。

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置密钥（仓库不含真实密钥）
copy codex_api_config.yaml.example codex_api_config.yaml          # 填入你的 API Key
copy 01_当前主线_Hermes\model_switch.yaml.example 01_当前主线_Hermes\model_switch.yaml

# 3. 文风验收（纯本地，无需 API）
python 01_当前主线_Hermes/tool_scripts/style_audit_single.py --chapters 1,2,3,4,5 --report

# 4. 生产新章节
python 01_当前主线_Hermes/tool_scripts/hermes_pipeline.py --chapter 6
```

> 换电脑 / 首次搭建请务必先读 **[项目交接文档.md](项目交接文档.md)**（含 BGE 模型路径、依赖、已知问题等关键注意事项）。
> 架构设计见 **[系统架构文档.md](系统架构文档.md)**；全局硬约束见 **[.trae/rules.md](.trae/rules.md)**。
> 项目完整迭代史与踩坑教训见 **[项目踩坑复盘.md](项目踩坑复盘.md)**（含被推翻的旧书《混沌灵根觉醒》，建议动手前先读）。

## 目录速览

```
├── 系统架构文档.md / 项目交接文档.md / README.md
├── requirements.txt / .gitignore
├── codex_api_config.yaml.example        # API 降级链配置模板
├── .trae/rules.md                        # 全局硬约束 v4.0
└── 01_当前主线_Hermes/
    ├── codex_config/                     # Agent 系统提示词
    ├── tool_scripts/                     # 工具脚本
    ├── worldbuilding_output/             # 世界观设定（终版_卷一设定.md 为权威）
    ├── memory_db/ tracking_db/          # 记忆库 + 追踪表
    ├── 03_报告与日志/                    # 验收报表
    └── 书库/九曲锈河/                      # 大纲 + 正文（定稿归档 / 历史备份）
```

## 安全说明

仓库**不包含任何 API 密钥或账号密码**。`codex_api_config.yaml`、`model_switch.yaml`、`账号密码汇总.txt` 均已加入 `.gitignore`，请本地自行配置。

## 进度

- 第 1-5 章：✅ 定稿（文风验收 5/5 通过，最低 8.4 分）
- 第 6 章起：⬜ 待生产
