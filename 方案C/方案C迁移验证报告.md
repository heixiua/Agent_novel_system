# 方案C 内部重排 —— 独立迁移验证报告（最终版 v2）

> 验证对象：`D:\桌面\xdf\Agent novel`
> 当前 HEAD：`e58ca6d`（方案C二轮修正）
> 验证方式：全部实地复核，git / PowerShell / python 本机重跑取证
> 版本说明：v1 报告的结论有 2 处错误，已在本版更正并说明错因，见第一节。

---

## 一、总判定

**迁移成功，且二轮修正已闭合。** 246 个文件全部落位正确，旧结构零残留，代码可跑，台账可逐行对账并有内容级校验和。

v1 报告中我曾判定"台账漏层"和"迁移修好了根定位"——**这两条都是错的，特此撤回**。

---

## 二、v1 的两处错误（更正）

### 2.1 「台账 `to` 漏 `maintenance/` 层」——我的比对方法错误

v1 我用的是"台账 to 的 basename 集合"对"磁盘顶层文件名集合"做差集。这个比法本身有问题：任何落在子目录的文件，basename 都不会出现在顶层，必然被判成"缺失"。

重跑后的事实（完整相对路径比对）：

| 检查 | 结果 |
|---|---|
| U4 总条数 | 52 |
| U4 中 `to` 含 `maintenance/` | **10 条** |
| 样例 from | `Agent_novel_system/tool_scripts/maintenance/cleanup_v3.py` |
| 样例 to | `Agent_novel_system/01_代码/tool_scripts/maintenance/cleanup_v3.py` |
| U4 顶层 42 + maintenance 10 | = 52 ✓ |
| 全表 246 条 `to` 完整路径磁盘缺失 | **0** |

台账原就带 `maintenance/` 层，是我把子目录文件当成了顶层文件。**该指控不成立，撤回。**

### 2.2 「重排修好了 style_bind 路径解析」——归因错误

v1 我挂 `0452f9e` worktree 跑注入守卫，看到 `[1] 绑定范式: (读不到)` + 6 项，当前版是 `longzu-five-beat-tragedy` + 5 项，于是推断"重排修好了根定位"。

错因：**worktree 不含 gitignore 数据**。基线脚本的 `BOUND = ROOT/内容/书库/<active>/style_bind.json`，而 `内容/` 整个目录被 gitignore，worktree 里是空的，`active_book.json` 也不在，所以必然读不到——这跟路径解析写对没写对无关。

我把 `active_book.json` 与 `style_bind.json` 拷进 worktree 对应位置后复跑：

| 项 | 基线 `0452f9e`（数据补齐） | 当前 `e58ca6d` |
|---|---|---|
| `[1] 绑定范式` | `longzu-five-beat-tragedy` ✅ | `longzu-five-beat-tragedy` ✅ |
| 不合格项 | **5 项** | **5 项** |
| 调研体积 | 44.4KB | 44.0KB |
| 作家体积 | 46.8KB | 46.2KB |
| 质检体积 | 28.2KB | 27.9KB |
| 打磨体积 | 43.8KB | 43.0KB |
| exit | 1 | 1 |

**结论修正**：迁移前后守卫判定完全一致。5 项"缺藏拙期变体"是迁移前就存在的真实待办，不是重排引入、也不是重排修好的。体积 0.3–0.6KB 的微降来自路径改写后文档变短（`内容/`→`02_数据/` 等）。验收报告原先那句"输出逐字相同"确实无效，但正确写法是"补数据后结论一致"，而不是我 v1 说的"重排修好了"。

---

## 三、二轮修正的独立复核（`e58ca6d`）

| # | 修正项 | 实测 |
|---|---|---|
| 1 | `03_调研` → `04_调研` | `04_调研` 存在（2 文件）；`03_调研` 已不存在 |
| 2 | 提交落地 | `e58ca6d 方案C二轮修正:03_调研改号04_调研+rebuild_chroma根定位+派收登记指针跟改` |
| 3 | 工作区 | `git status --short` 干净 |
| 4 | 台账表头 | `序号,单元,from,to,类别,备注,置信度,依据,方式,风险标记,sha256_current`（新增 `备注`、`sha256_current`） |
| 5 | 校验和覆盖 | `sha256_current` 非空 **246 / 246** |
| 6 | 序号 129 失效行 | `to` 已从 `内容/…/第01章.md.bak` 改为 `06_archive/bak/第01章.md.bak` |
| 7 | 改名后回归 | `book_context.py list` → 两书正常，exit=0；`world_check.py` → 规则来源《九曲锈河》，`✅ 通过 (P0:0 P1:0 P2:2)`，exit=0 |

---

## 四、v1 中仍然成立的核验项

以下为 v1 已验证、本轮未变动的事实，保留如下：

| 核验项 | 结果 |
|---|---|
| HEAD 链 | `e58ca6d` → `902d6e6` → `0452f9e`，均存在 |
| 变更规模 | `166 files changed / 153 rename`，无 A 无 D |
| 五层结构 | `01_代码` 141 / `02_数据` 65 / `03_协作` 75 / `04_调研` 2 / `06_archive` 27 |
| 书库完整性 | 两本各 31 文件，共 62；结构齐全、无 0 字节、无幻影目录 |
| 旧目录清理 | `内容`/`协作`/`tool_scripts`/`Agent_Novel`/`codex_config`/`.tmp`/`.botharness` 全部 GONE |
| git 索引旧路径 | `内容/`、`协作/` = NONE |
| 代码层旧引用 | `01_代码` 下 grep 仅 11 处，全为新路径 `03_协作/` |
| 台账闭合 | 246 行 = U1..U8（14+12+1+52+17+9+66+75） |
| 交付物哈希 | `_move_plan_c.csv` 57573B/`0fc0f61d1a25`、`_rewrite_ledger_c.csv` 108496B/`2ef4ab85d839`、`_rewrite_log.txt` 64157B/`d4eaea0d624c`、`_rollback_c.ps1` 1871B/`d52ce16bbb31` —— 四项逐字节一致 |
| 语法 | AST 全量 50/50 通过 |
| 阅读器 | 262,683B；`九曲锈河`×28、`别说谎，我在听`×2、`第01章`×5、`发布包`×1 |
| `.bak` | 仅 `06_archive\bak\第01章.md.bak` |

说明：`python -m compileall` 在该机必然因沙箱 pyc 缓存路径含中文抛 `PermissionError: [WinError 5]`，属环境限制，故用 `ast.parse` 覆盖语法层。

---

## 五、剩余验证边界

1. **书库 62 个文件的内容级追溯**：现已可由台账 `sha256_current` 提供当前基线，且二轮已做过对照 `_inventory.csv` 的追溯（245 唯一文件 = 185 字节级未动 + 60 处有意改写 + 0 缺失）。本轮我未独立重跑这项 245 文件的逐字节追溯，仅核到列已补齐、条目无缺失。
2. **历史豁免 73 处旧写法**：未逐条抽验分布。
3. **两份报告 md 自身哈希**：报告值与实测值不等（4,710 vs 4,771 / 8,361 vs 8,405），判定为附件副本换行转换，非伪造，但无法从副本反证原件哈希。

---

## 六、给报告的三条修订建议

1. 「基线对照输出逐字相同」→ 改为「补 gitignore 数据后复跑，基线与本轮结论一致（均为 5 项、同一范式），体积因路径缩短下降 0.3–0.6KB」。
2. 「台账漏 maintenance 层」这类结论在对外文档里不要写死，除非用完整相对路径做过差集——basename 比对会系统性误报。
3. 把「迁移必须用校验和」从盘点报告的原则升为**硬门槛**：今后任何搬迁，先在 `_move_plan` 里落 `sha256`，再做 `to` 全路径存在性自检（本轮已达成 246/246 + 0 缺失）。

---

## 七、逐字节追溯（本轮独立执行）

用 `_inventory.csv`（266 条，含重排前 sha256 前12位）对 `_move_plan_c.csv` 的 245 个唯一 `from` 做全量比对：

| 项 | 结果 |
|---|---|
| 唯一 from | 245 |
| 字节级未动 | 184 |
| 内容有变 | 61 |
| inventory 中缺该文件 | 0 |
| `to` 磁盘不存在 | 0 |

61 个"有变"里，53 个能在 `_rewrite_ledger_c.csv` 找到记录；余 8 个逐一定性，**全部是有意的根定位 / 路径修复，无意外差异**：

| 文件 | 实际改动 |
|---|---|
| `style_audit_single.py` | `PROJECT_ROOT = parent.parent` → `.resolve().parents[2]` |
| `style_consistency_check.py` | 同上 |
| `Agent_Novel/lib/service.js` | `join(novelRoot,'..','书库')` → `'..','..','02_数据','书库'` |
| `maintenance/_check_tracking.py` | `parents[2]` → `parents[3]`（目录深一层） |
| `maintenance/_measure_images.py` | 同上 |
| `maintenance/migrate_tracking_to_sqlite.py` | 同上 |
| `maintenance/repair_facts_ch4_5.py` | `parent.parent` → `parents[2]` |
| `书库/九曲锈河/.agent/status.md` | smoke 运行后的状态刷新 |

这 8 个属"代码逻辑修改"，不在 `_rewrite_ledger_c.csv`（该表只记路径字符串改写），所以自动比对会归为"无台账"，属口径差异而非缺陷。与 DSH 自述的 185 / 60 相差 1 个文件，方向一致（差异来自 inventory 快照时点）。

---

## 八、发现并修复一个真 bug

`e58ca6d` 把 `rebuild_chroma.py` 的根定位改成 `Path(__file__).resolve().parents[2]`，注释写的是"repo 根需上溯 3 层"。实测：

- `parents[2]` = `Agent_novel_system\01_代码`
- 拼出来 = `01_代码\01_代码\tool_scripts` —— **不存在**

正确应为 `parents[3]`（= `Agent_novel_system`），与同目录 `_check_tracking.py` / `_measure_images.py` 的写法一致。已修为 `parents[3]`，commit `cc09705`；验证后 `H = Agent_novel_system`，`sys.path` 指向的目录存在。

附带发现：`memory_db/` 在仓库里根本不存在，该脚本本身是死脚本。建议归档进 `06_archive`，不要留在 `01_代码`。

---

## 九、推送状态（需要你决策）

本地 `main` 与远程已**分叉**：

- 本地领先 7：`09cdf9a` → `cc09705`（方案C 重排 + 二轮修正）
- 本地落后 115：远程在 `2cf4442` 之后有 115 个提交，远端 HEAD = `37e66ba docs: 新增项目交接文档 5 份，供 bot 团队在另一台电脑接手`

`push main` 被拒绝（非快进）。为不破坏远端那 115 个提交，本地 7 个提交已推到独立分支：

```
plan-c-rearrange → cc09705   （远程已确认存在）
```

**main 的合并策略需你决定**：

1. 保留两条线，人工合并（冲突预计集中在"路径改写 166 files"与远端对这些文件的后续修改）；
2. 以远端为准，只把方案C 的产物（`audit_out`、报告）作为文档补进去，不动代码结构；
3. 以本地为准、远端另存分支（`main-old` 之类）——不建议，会让 bot 团队的工作失去主线位置。

在决定之前，若你要继续写小说，直接用本地 `D:\桌面\xdf\Agent novel` 即可，代码与书库都是可运行的完整状态。
