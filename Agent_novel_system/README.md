# Agent Novel System · 第二套（DSH Harness）

一套多 Agent **会话协作**的小说创作管线：世界观 → 细纲 → 正文 → 质检 → 打磨 → 追踪 → 记忆。作家/调研/质检/打磨是 dsh 会话内 agent，Python 后端只做持久化/校验/台账，不调模型写正文。支持多本书，每本自包含书库。

当前书库：**《九曲锈河》**（都市超能力/龙族风，5 章定稿）、**《别说谎，我在听》**（都市异能/系统流，2 章+发布包）。活动书见 `active_book.json`。

## 特性

- **四岗位会话**：调研 / 作家 / 质检 / 打磨，岗位包在 `03_协作/会话装填/`（一会话一 skill，范式从 `style_bind.json` 取）。
- **每书自包含**：`02_数据/书库/<书名>/` 含元数据/大纲/正文/记忆库/规则/追踪库，删书=删目录，互不污染。
- **一致性追踪**：人物/物品/关系/伏笔/地点入 `05_追踪库/<书名>.db`，`.agent/status.md` 机器现算进度与未回收伏笔。
- **三层质检**：代码规则（world_check + guard 家族）→ 语义审计（质检会话）→ 追踪完整性（book_context status）。
- **断档可恢复**：`03_协作/交接/派收登记.md` 派收流水（已验收才结单）+ `.agent/status.md` 机器进度。
- **不调模型**：脚本只做资产持久化与校验；第一套 6 级 API 降级链已随换代废弃。

## 快速开始

```bash
# 本目录下操作，Python 用本仓 .venv（3.13.8）
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 1. 机器验收（纯本地）
.venv\Scripts\python.exe 01_代码/tool_scripts\book_context.py list
.venv\Scripts\python.exe 01_代码/tool_scripts\book_context.py status --refresh

# 2. 代码级质检
.venv\Scripts\python.exe 01_代码/tool_scripts\world_check.py --file "02_数据\书库\九曲锈河\02_正文\第01章.md"

# 3. 写章节：走 dsh 会话四岗位（调研→作家→质检→打磨），不是脚本一键产章
```

> 换机/首次搭建：先读根目录 **[系统架构文档.md](../系统架构文档.md)**（v2.0）与 **[项目踩坑复盘.md](../项目踩坑复盘.md)**（第七节记第二套的坑）；全局硬约束见 **[.trae/rules.md](../.trae/rules.md)**；根目录 **[README.md](../README.md)** 为总入口。
> 第二套内部交接见 **[03_协作/交接/00-项目交接.md](03_协作/交接/00-项目交接.md)**，派收流水见 **[03_协作/交接/派收登记.md](03_协作/交接/派收登记.md)**。

## 目录速览

```
Agent_novel_system/
├── .venv/                        # Python 3.13 venv
├── active_book.json              # 当前活动书（本机状态）
├── requirements.txt / .gitignore
├── codex_api_config.yaml.example # 配置模板（真实 .yaml 已 gitignore）
├── 01_代码/                      # 代码层
│   ├── Agent_Novel/              # DSH 插件「小说工坊」（资产持久化/可视化/novel_* 工具）
│   ├── tool_scripts/             # Python 后端（book_context.py 为路径唯一入口）
│   │   └── maintenance/          # 迁移/修复工具
│   └── codex_config/             # 兜底 prompt（正常走会话不用）
├── 02_数据/                      # 数据层
│   ├── 书库/<书名>/              # ★ 每本书自包含
│   │   ├── 00_元数据/book.json / 04_规则/rules.json / style_bind.json
│   │   ├── 01_大纲与规划/（世界观设定.md / 总纲 / 卷纲 / 卷弧 / 细纲）
│   │   ├── 02_正文/ + 定稿归档/
│   │   ├── 03_记忆库/（facts.db + style_locks）
│   │   ├── 05_追踪库/<书名>.db / .agent/status.md
│   │   └── characters.json / foreshadow.json / items.json / chapter_continuity.json
│   └── knowledge/                # 写作方法论
├── 03_协作/                      # 协作层
│   ├── 会话装填/                 # 四岗位 prompt + skill 包
│   ├── 交接/                     # 项目交接 / 速查卡 / 派收登记 / 附录
│   └── 参考资料/                 # novel-agent-kit + 历史留档
├── 04_调研/                      # 质检报告（团队产出）
└── 06_archive/                   # 历史归档（不入库）
```

## 安全说明

- 真实密钥仅在本目录 `codex_api_config.yaml`（已 gitignore）；dsh 会话自带密钥，通常无需手动配。
- 书库数据、`active_book.json` 不入库；装插件红线：profile 里**绝不跑 `pnpm install`**（毁 junction + sharp 冲突）。

## 进度

- 《九曲锈河》：第 1-5 章定稿（2026-11-13 由第一套迁入，质检 M-15 核第 6 章开写阻塞中，用户审核后再定是否续写）
- 《别说谎，我在听》：第 1-2 章 + 发布包
- 待办：阅读器接入、facts.db 重建、根级 json 与 style_bind.json 补全（见质检报告）
