# Agent Novel · AI 批量小说生产系统

> 当前架构：**第二套 DSH Harness**（`Agent_novel_system/`）。第一套 WorkBuddy+Trae API 管线已废弃清理，其教训见 [项目踩坑复盘.md](项目踩坑复盘.md)。

一套多 Agent 会话协作的小说创作管线：世界观 → 细纲 → 正文 → 质检 → 打磨 → 追踪 → 记忆，全流程在 DSH Harness 会话内由岗位 agent 完成，Python 后端只做持久化/校验/台账，**不调模型写正文**。支持多本书，每本自包含书库。

当前书库：
- 《九曲锈河》— 都市超能力，对标《龙族》，5 章定稿（第 6 章待用户审核后决定）
- 《别说谎，我在听》— 现代都市异能/系统流，2 章（发布包）

## 快速开始

```bash
cd Agent_novel_system

# 1. 环境（本机已有 .venv，Python 3.13.8；换机则 python -m venv .venv 后装依赖）
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 配置密钥（dsh 会话自带密钥，通常无需动）
#    codex_api_config.yaml 已 gitignore；模板见 codex_api_config.yaml.example

# 3. 机器验收（纯本地，无 API）
.venv\Scripts\python.exe 01_代码/tool_scripts\book_context.py list
.venv\Scripts\python.exe 01_代码/tool_scripts\book_context.py status --refresh

# 4. 代码级质检（对单章）
.venv\Scripts\python.exe 01_代码/tool_scripts\world_check.py --file "02_数据\书库\九曲锈河\02_正文\第01章.md"
```

写章节走 **dsh 会话四岗位**（调研/作家/质检/打磨），岗位包在 `Agent_novel_system/03_协作/会话装填/`；派收流水在 `Agent_novel_system/03_协作/交接/派收登记.md`。不通过脚本"一键产章"。

## 目录速览

```
Agent novel/
├── Agent_novel_system/          # ★ 第二套主战场（详见其 README）
│   ├── 02_数据/书库/<书名>/        # 每本书自包含：元数据/大纲/正文/记忆库/规则/追踪库
│   ├── 03_协作/会话装填/           # 四岗位 prompt + skill 包
│   ├── 03_协作/交接/               # 派收登记 / 速查卡 / 项目交接
│   ├── 01_代码/tool_scripts/            # Python 后端（book_context 为路径唯一入口）
│   └── 01_代码/Agent_Novel/             # DSH 插件「小说工坊」
├── 系统架构文档.md              # 架构总览 v2.0
├── 项目踩坑复盘.md              # 迭代史与教训（第七节追加维护）
├── README.md                   # 本文
├── .trae/rules.md              # 全局硬约束 v4.1
├── 文件夹架构盘点.md / 03_调研/ # 盘点与调研报告
└── 阅读器/                     # 独立阅读器（待接入验证）
```

## 文档索引

| 文档 | 用途 |
|------|------|
| [系统架构文档.md](系统架构文档.md) | 第二套架构 v2.0（目录/Agent/工具链/流程/质检/决策） |
| [项目踩坑复盘.md](项目踩坑复盘.md) | 两本书 + 两套系统全部踩坑史，**动手前先读**；第七节追加维护 |
| [.trae/rules.md](.trae/rules.md) | 全局硬约束（七阶/职位-阶位/黑名单/文风/工具规范） |
| [文件夹架构盘点.md](文件夹架构盘点.md) | 双系统并存期边界登记（历史盘点） |
| `Agent_novel_system/03_协作/交接/00-项目交接.md` | 第二套内部交接 |
| `Agent_novel_system/03_协作/交接/派收登记.md` | 派收流水（到点点名、已验收才结单） |

## 安全说明

- 真实密钥只在 `Agent_novel_system/codex_api_config.yaml`（已 gitignore）。dsh 会话自带密钥，第一套+根目录的 `codex_api_config.yaml`、`账号密码汇总.txt` 已按用户决定删除。
- 书库数据（`02_数据/书库/`）不入代码库；`active_book.json` 为本机状态不跨机同步。
- 装插件红线：profile 里**绝不跑 `pnpm install`**（毁 junction + 触发 sharp 冲突）。

## 进度

- 《九曲锈河》：第 1-5 章定稿（已迁入第二套，等质检通过+用户审核再定第 6 章）
- 《别说谎，我在听》：第 1-2 章 + 发布包（第 2 章语义层 P0:0 P1:0）
- 阅读器接入、facts.db 重建、style_bind 范式绑定：待办（质检 M-15 在核）
