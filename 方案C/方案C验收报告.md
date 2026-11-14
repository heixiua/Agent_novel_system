# 方案C 内部重排验收报告

- 执行时间：2026-11-14 16:18–17:00（一轮）；18:47–19:20（二轮修正：04_调研 改号 / 台账勘误补列 / rebuild_chroma 根定位 / 本报告订正）
- 基线 commit：`0452f9e`（重排前快照）　→　交付 commit：`902d6e6`（重排完成）＋二轮修正 commit（见 git log）
- 执行方式：P0→P6 事务化，P1–P3 每步失败即逆序回滚（P3 实际触发过一次口径修正回滚，机制正常）

---

## 报告一 · 迁移完整性

### 对账行（移动）

```
U1 .tmp 14 + U2 .botharness 12 + U3 .bak 1 + U4 tool_scripts 52 + U5 Agent_Novel 17
+ U6 codex_config 9 + U7 内容→02_数据 66 + U8 协作→03_协作 75 = 246 行 = _move_plan_c.csv 行数 ✓
```

每步实移数与计划数逐一相等（P3 首跑因校验口径未扣 .bak 曾误报回滚，修正后 65+75 通过）。

### git 对账（改写）

```
git show 902d6e6 --stat: 166 files changed, +293 / -285
≈ 台账批改 256 + _协作补漏 8 + 引号"协作"补漏 5 + 根定位表达式 15 + 树形图/结构注释 9 ✓
```

git 识别 153 个 rename（其中部分 100% 相似），旧路径全部从索引消失。

### 结构终态

```
Agent_novel_system/
├── 01_代码/（tool_scripts 52 + Agent_Novel 17 + codex_config 9）
├── 02_数据/（书库 65 + knowledge）
├── 03_协作/（75）
├── 04_调研/（2）※ 原 03_调研，2026-11-14 改号避免与协作层 03 前缀冲突（用户拍板）
├── 06_archive/（27，已 gitignore，正文快照不入库红线保持）
└── .venv / active_book.json / codex_api_config.yaml / requirements.txt 等原位未动
```

### 回滚能力

- 文件级：`_rollback_c.ps1`（kill_trash\audit_out，8 单元逆序，目标已存在即中止）
- 内容级：git `git revert 902d6e6` / `git reset --hard 0452f9e`（书库正文不入 git，但仅经历整体改名，未触碰内容）

## 报告二 · 产物可用性（smoke 实测）

| 检查 | 结果 |
|---|---|
| `py_compile` 全量 50 个 .py | **50/50 通过** |
| `book_context.py list` | **两本书全识别**（《九曲锈河》《别说谎，我在听》）；首轮 smoke 曾抓到 parent.parent 深度错位（书库空）→ 15 处根定位修复后复跑全绿 |
| `book_context.py status --refresh` | 《九曲锈河》进度/伏笔台账正常输出（"已定稿 1 章"为数据既有状态统计，非迁移损坏；书库文件只经历整体改名） |
| `world_check.py --file 第01章.md` | **exit=0**，十项检查跑完 ✅ 检查完成 |
| `check_injection_guard.py` exit=1 | **基线对照实验（公平版）证明迁移前后结论一致**：基线 worktree 补齐 gitignore 数据（style_bind.json 等）后复跑，同为 `longzu-five-beat-tragedy` + 5 项不合格（藏拙期变体相关），仅体积数字因路径改写微降 0.3–0.6KB——内容级发现（范式缺藏拙期变体），非迁移损坏。（更早一轮「逐字相同」的对照因 worktree 缺 gitignore 数据而失真，已作废重做） |
| `node --check` index.js / client.js | **语法 OK** |
| `build_reader.py` 重建 reader.html | 成功，**双书齐全**（九曲锈河 1 章正文 + 11 份大纲；别说谎发布包在列） |
| 幻影目录 | 首轮 smoke 曾在 `01_代码` 下生成幻影 `02_数据\书库\_none_`（仅 status.md 占位）→ 已删，复查无复发 |

### 改写覆盖（按你的铁律）

| 层 | 处数 | 说明 |
|---|---:|---|
| 四岗位装填包 + 总索引 | ~70 | 命令示例里的 tool_scripts 路径、内容/协作层名全部改新 |
| README ×2 / 系统架构文档 / .trae/rules.md | ~50 | 含树形图重排与规则路径 |
| 交接/共识/质检报告（活引用部分） | ~90 | |
| 代码字符串 | 13 | "内容"×8 + "协作"×5 |
| 根定位表达式 | 15 | parent.parent→parents[2] 等（smoke 抓出后修复） |
| gitignore ×2 | 结构注释 + 06_archive 规则 | |
| cordis.patch.yml / index.js | 已含正确新路径（novelRoot=01_代码/tool_scripts） | |
| **历史豁免（按你的决定不改）** | 73 处 | 00-项目交接/附录A-C/派收登记已完成行/踩坑复盘/架构盘点中的当时记述 |

### 外部注册核查

- `workspace.json`：绑的是仓库根 `D:\桌面\xdf\Agent novel`（未动）→ **无需改** ✓
- DSH 插件：未装 profile，改好的 cordis.patch.yml 待装时生效 ✓
- venv / 计划任务 / 快捷方式：无受影响项 ✓

## 追溯校验和（2026-11-14 补验）

> 盘点报告原文要求「书库不入 git，迁移时必须用校验和保证」；原 `_move_plan_c.csv` 无 sha256 列，流程与文档不一致。已补：

- **台账补列**：`_move_plan_c.csv` 全 246 行补 `sha256_current` 列（= 当前磁盘文件实测 sha256，0 缺失）；原表备份为 `_move_plan_c.csv.pre-repair.bak`。
- **勘误**：序号 129（U7 残留行）`to` 原为改名层计划值（`内容/…/第01章.md.bak`，计划期对同一文件双登记），实际由 U3（序号 27）归档至 `06_archive/bak/`——已按终态修正并加备注；其余 245 行 `to` 与磁盘一致（含 U4 的 10 条 maintenance/recovery 子层路径，from/to 均正确，无漏层）。
- **追溯验证**（`verify_sha.py`，对照迁移前 `_inventory.csv` 的 sha12；计划 246 行含序号 27/129 对同一 .bak 的重复登记，唯一迁移文件 245 个）：
  `245 = 185 字节级未动（全部正文章节/facts.db/大纲/人设数据）+ 60 处有意改写（59 处有改写台账对应 + status.md 为 smoke 刷新自写）+ 0 缺失 + 0 意外差异`
  SHA_DIFF 60 处逐个有主：01_代码 34、02_数据 7（共识×2、立项表、查缺报告、发布包×2 = 路径改写；status.md = 刷新自写）、03_协作 19，均在改写台账或 smoke 记录内，**无任何无主差异**。
- U4 顶层 42 + maintenance 层 10 = 52，与计划一致；`_rollback_c.ps1` 各 Back 目标核对无误。

## 交付物三列

| 文件 | 大小 | sha256 前 12 |
|---|---:|---|
| `audit_out/_move_plan_c.csv`（已补 sha256_current 列 + 序号129 勘误） | 73,987 B | `445b9b0f4e5b` |
| `audit_out/_move_plan_c.csv.pre-repair.bak`（修复前原表） | 57,573 B | `0fc0f61d1a25` |
| `audit_out/_rewrite_ledger_c.csv` | 108,496 B | `2ef4ab85d839` |
| `audit_out/_rewrite_log.txt` | 64,157 B | `d4eaea0d624c` |
| `audit_out/_rollback_c.ps1` | 1,871 B | `d52ce16bbb31` |
| `audit_out/方案C验收报告.md`（本文） | 以 git 工作区为准（自引用 sha 无法自洽） | — |

## 遗留说明

1. 历史文档中 73 处旧写法按豁免决定保留；若日后要"历史也统一"，可再跑一次台账批改（豁免名单置空即可）。
2. `阅读器/reader.html` 重建后 263KB（构建逻辑本就会去重数据，双书完整性已核）。
3. DSH 若重启，工作区列表不受影响；如需装回小说工坊插件，用 `01_代码/Agent_Novel/cordis.patch.yml`（路径已是新结构）。
4. 根目录 `03_调研/`（团队报告，5 份）保持原名未改；system 侧已改 `04_调研/`，两套命名空间不再撞号。根目录 `03_调研` 内 3 处自引用及派收登记中指向根目录报告的 3 处流水仍然有效，未动。
5. `rebuild_chroma.py` / `migrate_book_layout.py` 为旧全局布局（memory_db）时代的历史维护脚本，当前布局下已无输入（memory_db/ 不存在）；根定位已按新结构修正，仅供将来恢复旧布局时参考。
6. 2026-11-14 二轮修正 commit（改号 + 台账勘误 + rebuild_chroma 根定位）见 git log「方案C二轮修正」。
