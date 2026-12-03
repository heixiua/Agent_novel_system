# Skill 索引（2026-11-30 统一整理后）

> 之前 skill 散在 4 个地方（`_skills/upstream`、`_skills/library`、`.agents/skills`、`~/.dsh/skills`），
> 现在收敛成**三段式**：真源 / 生效 / gate专用。不再有第四处。

## 一、三段式结构

```
┌─ 真源（只在这里存文件）────────────────────────────┐
│  _skills/upstream/          37.3 MB               │
│    ├── taste-skill/         20.5 MB               │
│    ├── anthropic-skills/    11.5 MB               │
│    ├── impeccable/           5.0 MB               │
│    └── emil-skills/          0.3 MB               │
└───────────────────────────────────────────────────┘
                    ↓ junction
┌─ 生效（DSH catalog 从这里读）──────────────────────┐
│  ~/.dsh/skills/             8 个 junction         │
└───────────────────────────────────────────────────┘

┌─ gate 专用（不走 catalog，靠文件路径引用）──────────┐
│  .agents/skills/hallmark/       0.24 MB  sloplint │
│  .agents/skills/workbench-ui/   0.01 MB  gate.ps1 │
└───────────────────────────────────────────────────┘
```

**为什么 `.agents/skills` 还留着**：`gate.ps1` 用相对路径 `..\hallmark\scripts\sloplint.mjs` 引用，不走 catalog。这两个是真实目录不是 junction。

## 二、8 个可调用的 skill（指令名 ≠ 目录名，注意）

| 调用名 | 源目录 | 用途 |
|---|---|---|
| **`design-taste-frontend`** | `taste-skill/skills/taste-skill` | 反 AI-slop 前端设计。22 篇 references + 41 UI 片段 + 26 特效 + 12 脚本 |
| **`impeccable`** | `impeccable/.dsh/skills/impeccable` | 设计审查/打磨，60+ 命令（audit/polish/typeset/layout/critique…） |
| `emil-design-eng` | `emil-skills/skills/emil-design-eng` | UI 打磨、交互动画决策 |
| `frontend-design` | `anthropic-skills/skills/frontend-design` | 视觉方向、字体、避免模板感 |
| `canvas-design` | `anthropic-skills/skills/canvas-design` | 视觉构图 |
| `theme-factory` | `anthropic-skills/skills/theme-factory` | 主题生成（10 套预设） |
| `skill-creator` | `anthropic-skills/skills/skill-creator` | 造/改/评测 skill |
| `webapp-testing` | `anthropic-skills/skills/webapp-testing` | Playwright 测本地 web 应用 |

**★ 调 `taste-skill` 要用 `design-taste-frontend`**——指令名取 SKILL.md 的 frontmatter `name`，不是目录名。

## 三、本次统一做了什么

| 动作 | 效果 |
|---|---|
| `_skills/library` → `_archive/old-skill-playbooks-20261130` | 13 个旧 playbook（已被 upstream 完整覆盖）归档 |
| 删空的 `_skills/active` | — |
| `hallmark` 精简：6.77MB → **0.24MB** | 只留 gate 要的 `sloplint.mjs`，references(5.7MB)/agents/fixtures 移到 `_archive/hallmark-full-20261130` |
| 清理所有失效 junction | `.agents/skills` 下 7 个 junction 删掉（那个位置不生效） |

**验证**：精简后 `sloplint.mjs` 直跑正常，能报出真实问题（transition grid-template-columns / 颜色硬编码）。

## 四、新增 skill 的正确做法

```powershell
# 1. 完整 skill 放 _skills/upstream/<name>/
# 2. junction 到生效位置
New-Item -ItemType Junction -Path "$env:USERPROFILE\.dsh\skills\<name>" `
         -Target "D:\AI sandbox\dsh-sandbox\Replicate_anything\_skills\upstream\<name>"
# 3. 立刻验证（热加载，不用重启）——调 skill 工具，名字用 frontmatter 的 name
```

## 五、相关文档

- 加载机制完整答案：`_skills/加载机制答案.md`
- 全局规则：`~/.dsh/AGENTS.md` 的 D6 条
- 项目规则：`AGENTS.md` 第六节
