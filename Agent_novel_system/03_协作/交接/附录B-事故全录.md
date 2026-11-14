# 附录 B · 事故全录（真 bug 的根因 → 修复 → 防再犯）

> 数据来源：115 个 git 提交 + 会话实录 + `协作/会话装填/共享/事故_跨章骨架复写.md`。
> 只记录**实测复现过、且修了**的问题；「用户说像但复核不成立」的放在 §B.3。
> **读法**：接手后遇到类似症状，先在这张表里找根因形态，别从头调。

---

## B.1 时间线总表（按提交倒序，最新在前）

| # | 提交 | 日期 | 症状 | 根因形态 | 修复 |
|---|---|---|---|---|---|
| 1 | `cec9c13` | 11-12 | 第 2 章把第 1 章骨架整段搬过来，只换人名；全链路绿灯 | **跨章维度空缺** + 800 字范文注入 | 新增 `chapter_dup_check.py`；注入改 300 字 + `prev_facts`；文档加「事实源不是范文」；质检加第 5 项 |
| 2 | `35ec6ab` | 11-12 | 打磨报 4 项：① 翻案腔「不在A，在B」漏检 ② 字数口径打架 ③ 烟盒当标题候选 ④ ai_slop 误报 | 正则覆盖不全 + 三套字数口径不一致 | ①②修（见下）；③④复核不改 |
| 3 | `5f201f4` | 11-12 | 第 1 章 3:40→半小时后→3:52 倒退 18 分钟；第 2 章开头 2:30 比上章起点还早 | 时间/地点靠模型从散文里猜 | 作家在细纲定死 5 字段；`chapter_continuity.py` 自动抽时间戳 + `check/set/prev/list`；`snapshot.continuity` 锚点 |
| 4 | `a73a393` | 11-12 | 调研报「卷纲未存」但文件在；节拍恒空 | 读端还在用单卷旧文件名 | 对齐卷弧/FS 模板到已锁定事实 |
| 5 | `d2f1612` | 11-12 | 作家写出复沓散文（14 次「我没事」）；skill 注入过多且冲突 | **注入冲撞** + 范式缺「无翻转章」合法写法 | A 方案：精简四个会话 skill 注入 + 范式加藏拙期变体 |
| 6 | `4c9ff71` | 11-12 | 质检/打磨看到的 P1 数虚高，无法判断改前改后 | `cmd_check` 用 `it.get("level","P1")`，但 `world_check` 字段是 `severity` → 4 个 P2 被虚报成 P1 | `lv = it.get("severity") or it.get("level") or "P1"` |
| 7 | `4a043f3` | 11-12 | 「不是A，是B」翻案腔三个会话全被放过，P0=0 是假的 | `RE_FLIP` 只匹配 `不是A而是B`，漏 `不是A，是B` / `不是A。而是B` / `A不重要，重要的是B` | 扩正则 + `check_tone_guard.py` |
| 8 | `1aba2f3` | 11-12 | 打磨完再质检判「重写」→ 打磨全废且无法归因 | 流程顺序反了 | 顺序铁律 `质检 → 作家改 → 打磨 → 发布`；总纲前 10 章对齐卷弧（修旧 FS 编号 + 提前烧主线） |
| 9 | `9b3dea4` | 11-11 | 作家拿 5 章共用的弧目标当单章目标写 | 快照读 `卷弧` 不读 `细纲_第NN章.md`；细纲责任没归人 | 细纲归作家；快照优先读细纲；未出细纲时 `card.coarse=True` 报警 |
| 10 | `ce2440a` | 11-11 | 大纲里 FS 编号重复回收 / 弧与卷纲对不上 | 无大纲层一致性校验 | 新增 `outline_audit.py`（check/sync/chapters） |
| 11 | `077c820` | 11-11 | 「卷纲未存」误报 + 节拍恒空 | 读端硬编码 `卷一_卷纲_前10章.md` 旧文件名 | 改用 `第{N}卷` 约定；`check_file_contract.py` 静态扫描旧名 |
| 12 | `b1d423f` | 11-11 | 文档写 11 个工具，实际 12 个 | 文档滞后 | 3 处清单补齐 12 |
| 13 | `89fbec5` | 11-11 | 3卷×70章×3000字 被写成 120 万（实为 63 万） | 调研在 markdown 里手算，代码无校验 | 新增 `novel_book_meta` 写 `book.json` + 算术校验 + 字数对照表 |
| 14 | `8151342` | 11-11 | 写到第 2 卷就读不到本卷弧 | `_arc_paths` 硬编码只返回 `卷弧_第1卷.md` | 按章号定位卷号，全部卷弧按卷号兜底 |
| 15 | `b36e86a` | 11-11 | `delete-book` 报 `AttributeError: 'Namespace' object has no attribute 'confirm'` | argparse `--confirm-name` → `args.confirm_name`，dispatch 读 `args.confirm`；同类还有 `job-log` 的 `args.id`→`args.job_id`、`init-book` dispatch 缺失 | 逐个修 + 新增 `check_api_contract.py`（parser↔dispatch↔`args.X` 一致性） |
| 16 | `31b6a1e` | 11-11 | 项目里还留着一条直调 LLM 的路径 | `codex_api_call.py` | **删除**。全项目不再有任何脚本调 LLM |
| 17 | `e7b580d` | 11-11 | 三个会话各自报了真问题 | 逐个核实后修 | — |
| 18 | `06b0573` | 11-11 | 流程缺总纲/卷纲归属、缺打磨环节 | 职责链不全 | 调研职责扩到总纲/卷纲 + 新增打磨会话 + 3 个新工具 |
| 19 | `96fa0a5` | 11-11 | 架构改了，三会话装填文档还是旧的 | 文档滞后 | 全部重写 |
| 20 | `01a8acf` | 11-11 | 黑名单抓不到新出现的 AI 腔 | 规则化 vs 黑名单 | 提取 writing-dna-skill 有用部分 + `ai_tone_check.py` 接入 |
| 21 | `620aa0c` | 11-11 | `协作/` 5 层散乱、skill 副本、旧项目残留、5.1MB 备份 | 目录膨胀 | 收成 2 个目录，删重复 |
| 22 | `e3e59dc` | 11-11 | 文档路径全错（`_协作` / `novel_workspace` / `书库`） | 目录精简后没同步 | 全量替换为 `协作/` / `内容/` / `内容/书库/` |
| 23 | `37b87e1` | 11-11 | 11 层目录 | — | 精简到 5 层 + 装备物品三层落地 |
| 24 | `d36b2d2` | 11-11 | **改 workspace 源码，重启也不生效** | `cordis.patch.yml` 的 `novelRoot` 硬编码旧路径 | 改配置。教训见附录 C |
| 25 | `7899e9e` | 11-11 | 插件里还留着旧产线入口 | — | 删 6 个流水线模块 + 20 个旧脚本，改引导式 |
| 26 | `aa05336` | 11-11 | 插件代替会话推理 | 架构走偏 | 注册 8 个会话工具（后扩到 12） |
| 27 | `c2f3e88` | 11-11 | 无资产注入器 | — | 新增 `book_snapshot.py`（架构纠偏核心） |
| 28 | `4af2373` / `2939ad7` | 11-11 | 书库被 git 跟踪、空书库噪音 | `.gitignore` 路径不对 | 书库与运行时产物不入库 |
| 29 | `b44cbed` / `c9b9b29` | 11-10 | **三版总纲全部超时** | `force_first` 失效 → 三个候选全挤同一个账号；并发 3 太高；部分失败整批丢 | 超时自适应 + 并发降 2 + 部分失败保留；后又修 `regen` 参数被箭头函数吞掉 |
| 30 | `a2e89e1` | 11-10 | 白屏 | 可选字段裸 `.replace` | 加空值保护 |
| 31 | `f68a719` | 11-10 | 白屏回归 | 任务接管未探测存活 + 轮询连续失败不停 | 两处都修 |
| 32 | `3ceb246` | 11-10 | 世界观与总纲主角名不一致 | 主角名缺省时各自起名 | 问卷主角名全链路锁定（`9bce27f`），禁止总纲/规则/世界观改名 |
| 33 | `c9b64fb` | 11-10 | 保存失败 | `groups.id` 缺 `env:` 前缀 | 补前缀 |
| 34 | `1509abb` / `82ded80` / `76d47ca` | 11-10 | 模型配置：中文账号名分不清、供应商重复、模型被截断、英伟达不可见、被本地 yaml 限制 | 配置层多处 | 逐项修，模型选项改从 DSH 原生配置取 |
| 35 | `1edaf6f` | 11-08 | 中文乱码 + 续写重复，第 6 章首次跑通 | 编码 + 续写逻辑 | 两处都修 |
| 36 | `08ae304` | 11-08 | prompt 太长 | — | 瘦身 53% + 换推理模型 |
| 37 | `21561d3` / `23b6d1f` | 11-07 | 第 6 章跑不动 | 目录扁平化/编码连带 | 逐个修 |
| 38 | `be737c3` / `1be2c50` | 11-07 | 细纲读不到设定；意象打卡 | 路径 + prompt 硬要求「每章至少 3 个意象」 | 设定归位；prompt 改掉 + 代码级兜底检测 |
| 39 | `ca5646d` | 11-07 | 7 层目录 | — | 目录扁平化，取消 `01_当前主线_Hermes` 层 |
| 40 | `2cf4442` → `bc7f971` | 11-06~07 | 旧书《九曲锈河》/《混沌灵根觉醒》遗留 | 早期系统重建 | 多书化 `book_context` 唯一入口 + 新书初始化；旧书 `7762876` 彻底删除 |

---

## B.2 六个「最值得记住」的根因形态

### 形态 1：静默失效比报错更危险

`4a043f3`（正则漏匹配）、`4c9ff71`（字段名字取错默认 P1）、`077c820`（旧文件名兜底）、`b36e86a`（`args.X` 拼错）、`f68a719`（`?.` 可选链把方法不存在变成空数据）——这些**都不抛异常**，只是「看起来正常但结果是错的」。
**防再犯**：每个检查器都配一个 `check_*_guard.py` 守卫，用正例+反例验证判据没退化。目前 7 个守卫，改任何检查器后必须全跑一遍 `exit=0`。

### 形态 2：只做单章检查，跨章问题永远隐形

`cec9c13` 前，四套检查器全绿而第 2 章复刻第 1 章。**这是本项目最贵的一课**。
**防再犯**：`chapter_dup_check.py` 做跨章比对；`chapter_continuity.py` 做跨章时间；`novel_audit` / `outline_audit` 做跨章结构。任何新检查器先问「范围是一章还是多章」。

### 形态 3：给模型的「上文」是事实还是范文

800 字上章原文 = 最强模仿样本。`book_snapshot` 改成 300 字 + `prev_facts`（结尾落点 / 已用过的长句清单）+ 硬红线。
**通用规则**：给约束，不给范文。见 `事故_跨章骨架复写.md` §五。

### 形态 4：口径不统一 → 下游全线打架

`35ec6ab`：
```
book.json/get_settings   2500-3000
范式藏拙期变体           2200-2800
打磨 00-启动             <2500 回作家
publish_meta             chars_ok:false
```
第 2 章 2200 字按范式达标、按工具不合格。**没有全局改 `book.json`**，而是加 `book_settings.chapter_word_range(book, chapter)` 作单一事实源，`cmd_save_chapter` / `publish_meta` / 打磨文档三处统一消费。
**防再犯**：`check_wordrange_guard.py` 验证三处口径一致。

### 形态 5：规则之间打架，模型只能注水

`d2f1612`：范式要求「每章 ≥1 公开翻转」，卷弧 V1-A 要求「藏拙期不点破、无爽点」。作家被两条互斥规则逼成反复端详物件 + 翻案腔金句，第 1 章重写 3 轮。
**修法**：不是删规则，是给范式补「藏拙期变体」这个**合法例外**。
**判断口径**：约束打架时，先问「是不是缺一个状态分支」，别急着改下限。

### 形态 6：注入过多 = 稀释

`d2f1612` / `check_injection_guard.py`：作家会话曾装 6+ skill，其中 `consistency-warden`（战力/种族/地理）与 `character-consistency`（群像 OOC）在都市异能单主角书里没有用武之地，却各占 ~4KB 上下文，稀释必装 skill 权重。质检装 `less-ai-tone`（改写手册）与「只审不改」直接冲突。
**纪律**：一份 skill 只装一个需要它的会话；范式从 `style_bind.json` 取、互斥；装了却无权限执行的一律去掉。

---

## B.3 复核后「不改」的项（同样重要，别重复提）

| 报的问题 | 复核结论 |
|---|---|
| `publish` 把「烟盒」当标题候选 | **是设计**：返回的是「原料，不是成品」，`note` 已明写「由打磨会话重写」。打磨人工重写就是正确路径 |
| `world_check` 对疑问句报 `ai_slop` | 单句探针只报 `sensory_low P2`，**未复现 ai_slop**；原文是自然疑问句 + 本书主题表达，按「范式 > 通用规则」保留 |
| 第 1 章前 3 行 139 字 > 范式 ≤120 字 | 实测确有超出，但判为 P2（不影响阅读），未修 |
| `第 2 章` 与 `定稿归档` 差 4 字 | 正文在归档后被作家再改过（当前 2204 vs 归档 2200），属**待办**不是 bug，见主文档 §5.2 |
| 第 1 章 `p1=2` / 第 2 章 `p1=4` | P1 是「建议改」，按设计由作家/质检判断，不是缺陷 |

---

## B.4 Windows / 工具链踩坑（零散但反复出现）

| 坑 | 正确做法 |
|---|---|
| Python 输出中文 GBK 乱码 | 所有命令加 `-X utf8` 或 `$env:PYTHONIOENCODING="utf-8"`；脚本内 `sys.stdout.reconfigure(encoding="utf-8")` |
| PowerShell 内联中文 JSON 反复炸（`参数不是合法 JSON` / `unterminated triple-quoted string` / `expecting property name`） | **写临时 `.py` / `.json` 文件再跑**，别内联 |
| PowerShell `$home` 只读变量报错 | 换变量名 |
| `head` 不是 PowerShell cmdlet | 用 `Select-Object -First N` |
| git commit message 用 here-string 带 NUL | 写 `_cm.txt` 用 `write` 工具落盘，再 `git commit -F _cm.txt` |
| `style_rules.py` 缺 `rules.yaml` 时静默返回 `{}` 导致黑名单全失效 | 配置加载失败必须**响亮报错或显式兜底**，不能静默 |
| `read` 连续失败 3 次同一路径 | 换手段，别重试同一调用（工作区记忆 `mem_befaffd20ee0`） |
| `check_api_contract.py` v1 扫注释 → 把已修代码报成坏 | 先 strip 注释再静态分析 |
| `cmd_book_meta` 没进 `CMDS` dict → argparse `invalid choice` | 新增命令必须同时进 parser、dispatch、CMDS 三处 |

---

## B.5 复现/回归命令（接手后每次改动都跑）

```powershell
cd "D:\AI sandbox\dsh-sandbox\Agent_novel_system"
$env:PYTHONIOENCODING="utf-8"
$py = ".venv\Scripts\python.exe"

# 7 个守卫，应全 exit=0
foreach($g in @("check_api_contract","check_file_contract","check_tone_guard",`
  "check_continuity_guard","check_injection_guard","check_wordrange_guard","check_dup_guard")){
  & $py -X utf8 "tool_scripts\$g.py" *> $null; "$g = $LASTEXITCODE" }

# 三套跨章检查
& $py -X utf8 "tool_scripts\outline_audit.py" check --book "别说谎，我在听"
& $py -X utf8 "tool_scripts\chapter_dup_check.py" book --book "别说谎，我在听"
& $py -X utf8 "tool_scripts\chapter_continuity.py" check --book "别说谎，我在听"

# 语法
node --check "Agent_Novel\lib\novel-tools.js"
```

**当前基线（2026-11-12 14:30 实测）**：7 守卫全 0；`outline_audit` `ok=true P0=P1=P2=0`；`chapter_dup_check` P0=0 P1=0；`chapter_continuity` `p0=0, issues=[]`；第 1 章 `p0=0 p1=2`、第 2 章 `p0=0 p1=4`。
