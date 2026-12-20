# AGENTS.md · Replicate_anything（小说系统工作区）

> 本文件由 DSH `@deepseek-ai/dsh-agent-instructions` 自动加载，**每一轮对话都会进入系统提示词**。
> 作用：把"反复被纠正的教训"从会话记忆提升为项目级强制约束。
> 位置生效范围：**仅本工作区**（`D:\AI sandbox\dsh-sandbox\Replicate_anything\`）

---

## 一、这个项目是什么（先说清楚，否则会持续跑偏）

**产品是「系统」，不是「小说」。** 小说只是验证系统能力的测试用例。
- 目标是：把每个功能模块做扎实 → 可部署 → 可卖
- 不是：把某一章小说改好
- 判断一个改动值不值得做，标准是：**它让系统更完整，还是只是让某篇稿子更好看**

当前阶段：**地基期**。系统离上线很远，重点是把框架、模块、存储、前后端分层做对。

---

## 二、铁律（违反即返工）

### T1 所有东西不能靠 AI 自觉
大模型会丢中间内容、压缩上下文后忘事，连 prompt 和 skill 注入都不可靠。
所以「防失忆 / 防重复 / 防矛盾」**必须代码级闭环**：
- 生成前：代码确定性算出禁重复/禁矛盾清单并注入
- 生成后：代码提取校验
- **凡靠"AI 自觉 / 一看便知"的规则，一律视为未闭环**

### T1b 判断"功能有没有"必须查机器真源，不许凭记忆（2026-12-20 立）
用户多次纠正："你说想补 XX，我说可能我们本来就有了但你没查"。
- **机器真源**：`docs/research/_maliang_full_products_20261220/功能清单.json`（由 `scripts/scan_features.py` 从磁盘扫描生成，重跑刷新）。
- **铁律**：动"补 X / 新建 X"之前，先读此 JSON + grep 验证磁盘；答不出查了哪些路径＝没查＝不许动手。
- 曾误判为"没有"的：去AI味API、本地文风检查、知识图谱增量建图、待确认实体promote——其实都有，只是我忘了。

### T2 判据全绿 ≠ 好文章
2026-11-30 实证：style_check 全绿（中位55/长段0.49/零P2），用户实读判定"质量堪忧、逻辑漏洞"。
- 机检只能防低级错误（电报体、悬空设景、时间矛盾）
- **判不了**：逻辑自洽、人物动机、情节合理性、情绪层次
- **禁止**用机检绿灯宣称"质量达标"。质量只能人读判定。

### T3 落盘必须读回验证
写文件后必须读回来确认，不能只看 API 返回的 `ok:true` / `count:N`。
历史事故：foreshadow add API 漏了 `p.write_text`，只改内存就返回成功——**API 假装成功但零落盘**。

### T4 报完成 ≠ 真完成
宣称"已落地"之前必须**实际点过/跑过**。
历史事故：说"资产可见化完成、点开看全文✅"，实际从没点过，结果 3 个 bug（路径口径不一致/缓存键冲突/目录读不到）。

### T5 盘点必须穷尽
不许"看了一部分就说盘全了"。用户为此严厉纠正过多次。
- 盘一个界面：每个 tab、每个按钮、每个弹窗都要点
- 盘一个系统：不能只盘马良，笔灵/BizNovelStudio 也要
- 盘一个功能：不能只盘章纲，侧边栏目录也得盘

### T5b "照抄"＝像素级对齐，不是"功能有了"（2026-11-30 用户明确）
用户原话："什么叫抄？他架构长什么样我就要什么样，主按钮下面有几层我就要几层，点击后弹出什么内容、宽度多少、长度多少、是不是悬浮可拖动，要一模一样。看看我们四个按钮和人家四个按钮——人家下面分了几十层，我们呢？"
- **功能对齐 ≠ UI 对齐**。有按钮、能点击只是"功能有了"，不算抄。要做到：层级数、弹窗字段、尺寸(宽/高)、交互(悬浮/可拖动/折叠/右键菜单)全部一致。
- **2026-12-07 二次改口：UI-01 书脊工作台被否，恢复 UI-01 前旧版**。用户原话“太丑了，复原之前的样子”；恢复暖纸、顶栏模式条、左目录树、右侧 AI 条件栏的旧骨架。**书脊 56 / 靛青纸 / 底部墨条 / 顶栏去模式条暂停，不再当目标**；后续是否再做差异化，必须用户另行拍板。
- 对标方法：浏览器登录态抓真实 DOM（哪些按钮→点开什么菜单/弹窗→字段/尺寸/交互），逐项落到已有产品文件，不新建平行实现。

### T6 "要补 X"是猜测，动手前必须强制查证（2026-11-30 立）
根因：用户在场时会质疑"我们可能本来就有"，不在场时 AI 就把"猜测要补 X"直接执行成造轮子。
实证：装配快照报"3 项缺失"（上一章状态/声纹/文风样本），一查磁盘全都有——是 `context_assemble.py` 读错路径/字段，不是数据缺。
**铁律**：T1 不只用在"生成内容防失忆"，同样适用于"AI 决定要不要动手"这个决定本身。
- 任何"要补 X / 要新建 X"的念头，**先读台账 `docs/workbench-notes/_已有功能汇总与优化点池.md` + 对磁盘穷尽 glob/grep**，确认真不存在才动手
- 报"缺"之前必须给出查证证据（查了哪些路径、找到什么）；答不出＝没查＝不许动手
- "我记得先查一下"＝靠 AI 自觉＝违反 T1。**盘点动作必须每轮强制做，不靠临场记忆**
- 优先修"读取逻辑 bug / 接已有资产"，最后才考虑新建

### T7 质量约束必须写成"代码能算的量"（2026-12-09 立，五轮实测）
**根因**：给模型下质量约束时，写"短句带刺"这种形容词等于没写——实测只涨 2.4 个点；换成数字立刻见效。
**三层错误，一层比一层深**（同一个模型、同一份 premise，只改注入，对白占比 21.3% → 41.9%）：
1. **形容词 → 数字**：「短句带刺」→「对白占比 40–55%」
2. **百分比 → 绝对量**：「对白占比 40–55%」（模型要做除法）→「**对白汉字 900–1500 字**」（直接数）
3. **只给禁令 → 禁令+替代**：「感叹号 ≤2」（1/3 达标）→「≤2，情绪最重那句用短句+动作+报价代替」（3/3 达标）
**配套两条**：
- **阈值单一来源**：同一个数只许在一处定义（`style_library.QUANT`），契约/质检/返修全部引用。踩过：契约写 2200–2600、质检判 2200–2800，模型按 A 写被 B 判。
- **量化必须代码算**：新增 `measure_style()` 精确算指标，把结果作为事实喂给质检，模板里写"直接采信，不要自己重新统计"。
**完整规范**：`docs/notes/Prompt量化契约写法规范_20261209.md`（含检查清单、实测基线、可复用到章纲/声纹/伏笔的写法）
**判断标准**：这条约束在代码里能不能被算出来、在质检里能不能被报出来？两个都不能＝形容词式约束＝等于没写。

---

## 三、用户偏好（明确表达过的）

### 沟通方式
1. **不要默认用户说的都对**。我在很多领域比用户强，可以质疑、可以反对，但要给理由。
2. **但语义逻辑、视觉审美上，用户比 AI 强**——这两块用户说了算。
3. **要主动推演二阶三阶**，不要"问一次解决一次"。例：说"三栏有问题"→ 要想到功能收纳、组件排版、悬浮弹窗、功能位置摆放。
4. **讨论优先于动手**。设计类、架构类工作先说清方案再写代码。
5. **要什么给什么，不要用文字描述代替落地**。"你用文字描述我无法相信，落地才能看得见"。

### 做事方式
6. **不用 AI 自动建 goal**，除非用户说"我要去干嘛、长期不在线"。
7. **定时任务不要随便开**。用户在场拍板阶段不开。
8. **不要问"要不要我继续"**，该做的直接做完。
9. 少说废话，直接给结论和动作。

### 内容偏好
10. **禁止 emoji 当图标**、渐变、嵌套卡片、double border+shadow。
11. **正文是主角，chrome 要退让**。写作态不要常驻右栏（马良实测：AI 栏 0 宽）。
12. **主色系恢复暖纸**（UI-01 前；2026-12-07 用户二次改口）。靛青纸不默认、不上线；旧“暖米白 + 墨绿”仍是默认。整体布局恢复 UI-01 前旧版；**书脊/靛青/底墨条暂停**，不再把三栏/320 左栏/顶部模式条当“旧目标”去改。

---

## 四、踩过的坑（别重踩）

### DSH 相关
| 坑 | 教训 |
|---|---|
| 装 npm 包后不查 allowBuilds 占位符 | 会破坏用户后续装所有插件的能力，症状出现在别人装时，无法归因。装完必须 `pnpm install` 验证 |
| 用 Copy-Item 往 node_modules 塞插件 | 破坏 `.modules.yaml`，曾连带毁掉 dsh-llm-fallbacks。必须 `pnpm add` |
| 装插件不先退进程 | 必须完全退出所有 DeepSeek Harness.exe |
| cordis.patch.yml 的 HMR watcher 指向 node_modules | 递归持有目录句柄，导致 ERR_PNPM_EPERM，重启无效 |
| 调 Host 服务凭记忆写方法名 | 必须 `cordis_inspect` 核对。`sessionController` 只有 `events(request, signal)` |

### 本机环境
| 坑 | 教训 |
|---|---|
| 无 PowerShell 7 | `.ps1` 的 gate 要直接 `node xxx.mjs` 跑 |
| git 全局代理指向已失效的 `127.0.0.1:7899` | 已清除。GitHub 走 `gh-proxy.com` |
| PowerShell 写 UTF8 带 BOM | 服务端 `json.loads` 会拒。已改 `utf-8-sig` 容错 |
| PowerShell 5.1 读 UTF-8 **无 BOM** 的 `.ps1`，中文注释会把 `\r\n` 吞成双字节，后续代码被并进注释行 | 给 PS 5.1 跑的 `.ps1` 不写中文注释（纯 ASCII），或必须存 UTF-8 with BOM。实证：`start_r7.ps1` 的 `if ($EnvFile) {...}` 整行被注释掉，`MOAN_ENV_FILE` 注入静默失效、脚本仍"成功"退出（2026-12-06 R7b） |
| `clamp()` 用在 `#hlLayer` 左右 padding | 百分比按不同包含块解析，高亮会错位。必须固定 px |
| 换了 exe 图标，桌面还显示旧图标 | 不是没打进 exe，是 Windows 图标缓存（`%LOCALAPPDATA%\Microsoft\Windows\Explorer\iconcache_*.db`，约 15 个）。处理：结束 explorer → 删 iconcache_*.db → 重启 explorer。先 `ExtractAssociatedIcon` 验 exe 内图标，再动缓存，别反过来 |

### 小说系统
| 坑 | 教训 |
|---|---|
| 章纲卡写"四年后" | AI 会推算错年号（写成"大同十五年"，真源是"太清三年"）。**硬设定必须写死原值，禁相对表述** |
| 只读 skill 的 playbook 摘要 | 3-6KB 摘要 vs 完整版 4400 行。UI 一直丑的直接原因 |
| 卷弧卷纲把第一章写死了 | 换模型重写也没有变化——问题在设定层不在写作层 |
| 清理时把产品标准当旧笔记删了 | `_好稿标准_B写手指令.md` 被批量删（它自称"唯一质量标准"，`context_assemble.py` 仍按文件名取路径）。判据：**报告/总结/交接/旧计划可删；标准、口径表、prompt 源、台账不在此列**，删前 grep 文件名是否被代码引用 |
| 测试文件在模块级 `from lib.db import ...` | pytest 收集阶段就把 `settings.data_dir` 固化到真实目录，全量跑时悄悄连**用户真实库**（token fixture 401「密码不正确」，55 个用例全 error，差点污染用户书库）。规矩：测试模块**只许在函数/fixture 内** import `lib.*`；`conftest.isolated_data_dir` 已加断言，settings 不指向临时目录就整场红 |
| 打包版不跑 alembic | `create_all` 只建表不加列。老库缺新列 → 该模块所有接口 500 → 前端 `Promise.all` 一挂全挂（表现为「0 章」+「第1章已存在」）。规矩：`init_db` 后必须跑 `_add_missing_columns` 幂等补列；前端初始化一律 `Promise.allSettled` |

---

## 五、项目结构约定（2026-11-30 架构升级后重排）

> **重大变更**：从「自研单页 + 手写 Python HTTP」升级为「backend(FastAPI) + frontend(React) + engine(Python引擎)」。
> 用户原话："现在是自研单页，以后上线部署给别人用呢？肯定不能这样搞的啊"
> 架构决策见 `docs/architecture/架构升级_自研单页到可部署产品_20261130.md`，重排方案见 `docs/architecture/架构_目录重排方案_20261130.md`。

```
Replicate_anything/
├── backend/              ★ FastAPI 后端（E2E 20项已通过）
│   ├── lib/              共享层：config / db / models / path_safety
│   ├── server/           HTTP层：app / auth / error_handlers / _win_loop_patch / run_dev
│   │   ├── routers/      按业务域：health / auth / books / chapters / assets / tasks
│   │   └── services/     业务服务层
│   ├── alembic/          数据库迁移
│   └── tests/            unit / integration / e2e 分级
├── frontend/             ★ React 19 + TS + Vite + Tailwind（骨架已跑通）
│   └── src/{api,app,components,features,styles}
├── engine/               ★ Python 引擎（纯代码 2.5MB，零数据）
│   ├── paths.py          ★ 路径唯一出口（PATHS 常量）
│   ├── gates/ roles/ templates/ config/
│   └── *.py              47个引擎脚本
├── corpus/               ★ 研究语料与资料（124MB，原 engine/07_资料）
│   ├── 研究资料/蒸馏语料/  epub 抽出的 txt
│   ├── 风格范式/          8个风格 md
│   └── *.txt *.epub      蒸馏用原文
├── library/              ★ 书库真源（正式书稿，不混研究语料）
│   └── <book>/{chapters,outlines,canon,materials,bible,dna}
├── storage/              运行时数据（按 user/book 隔离）
├── docs/{architecture,notes,research}
├── workbench-legacy/     旧单页（迁移完成后归档）
├── scripts/
├── _archive/             归档（不删，保追溯）
└── .agents/skills/
```

**参考项目位置**（不占本工作区体积）：
`D:\AI sandbox\dsh-sandbox\novel-research\`（用户约定：一个文件夹一个工作区）

**★目录铁律（2026-11-30 立，tree_audit 机检）**：
1. **代码目录零数据**：`engine/` `backend/` `frontend/` 内不允许出现 >5MB 非代码文件。
   语料归 `corpus/`，书稿归 `library/`，运行数据归 `storage/`，归档归 `_archive/`。
2. **路径不许硬编码**：引擎内所有路径从 `engine/paths.py` 的 `PATHS` 取。
   历史教训：5 个文件各自写 `07_资料`，语料一搬就断。
3. **单一命名体系**：目录名英文 kebab-case；中文只允许出现在 `library/<书名>/` 和 `_archive/`。
4. **一次性实验必须归档**：不许留在根目录（历史：dna_work 1017 文件堆在顶层）。

**四条地基规则**：
1. **prompt 不许内联** —— 产品级 prompt 写到 `engine/roles/` 或 `backend` 的 prompt 模块，注册制取用，改必升版本。
2. **长任务必须进任务系统** —— 用 `tasks`（含 step 级 checkpoint：plan/draft/check/commit），不许黑盒跑。
3. **文件即真源** —— 内容存文件（可读/可改/可 git），DB 只存索引/状态/用户/任务，**不存正文**。
4. **路径必须走 safe_join** —— 所有接受用户路径的接口防穿越（历史踩过 /api/edittext 的洞）。

**文件长度**：单文件 1200 行建议 / 1300 行硬阈值，超了必须按职责拆到 `domain/ application/ infrastructure/ http/`，不许建 helper/utils 这种无主文件。

**后端分层强制**：`lib` 不得依赖 `server`（import-linter 契约），依赖方向单向。

---

## 六、当前主线（会变，变时更新）

**2026-11-30 架构升级（用户拍板：自研单页不能交付给别人用）**

**2026-12-08 交付 dist100（一键开书/机检/装配三件）**：
- 机检闸口 4→8 项：接 `ai_tone` / `character_voice` / `dialogue_wall` / `cliches`；P0 进入 summary 并阻断自动写入；体检路由统一走 `collect_issues`（番茄项不再被丢）。
- 一键开书：世界观改七节（力量/势力/地理/资源/规则/禁忌/切口），另生成结构化图谱 `canon/世界观图谱.json`（realms/rules/factions/forces/locations/relations/resources/entries，数量与 id 引用代码校验）；文件名对齐 `outline_audit`：`总纲_定稿.md` → `卷纲_第1卷.md` → `卷弧_第1卷.md`。
- 图谱拆三块生成（力量/势力关系/地点资源），单块校验失败只重试该块；避免长 JSON 一次写崩或超时。
- 装配 7→13 块：补世界观、总纲、卷纲、卷弧、风格范式+正面样本、`canon/clock.md`；旧书 `总纲_第1卷.md` 作总纲兜底，不与卷纲重复喂。
- P1 阻断自动采纳时，一键开书仍把草稿落成 `chapters/第01章.md`（status=draft），不再留 0 章空书；`check_pass=false` 与 issues 原样回传。
- `parse_json_loose` 修模型把 `$\le$` / `$\rightarrow$` 写进 JSON 导致的非法转义/CR；`_write_verified` 统一换行后再读回。
- `canon_sync` 支持 `{"locations":[...]}` 顶层键，设定面板地点不再为 0。
- 阅读复核已删（dist94），底栏只剩 体检/写作诊断/总字数。
- 实包验收：`图谱验收-676045` 开书成功，1 章 2143 字（draft），13 块上下文，8 项 gate（P0=1/P1=1/P2=7），图谱 realms5/rules5/factions3/forces4/locations5/relations4/resources4/entries2；旧书《差评要有理有据》13 块 + 8 项同样通过。
- 后端回归：`250 passed, 1 skipped`。`_poc_exe` 只保留 `dist100` + 当前安装包（31,960,461 字节）。
- DB-05 复跑（2026-12-08）：dist100 包内前端 23 屏 903 控件（PASS 764 / SKIP 84 / REVIEW 10 / FAIL 20 / ERROR 25，45 条非 PASS 已逐条判定为导航卸载、折叠视觉、代理 502、空态无反馈等，无新增 P0/P1/P2）；布局 16/16、真实拖拽 4/4、品牌 source/dist 均 `hits=0`、包内 exe 启动 health 200；P0=0/P1=0/P2=3，准予进入内测。报告 `docs/reviews/内测清扫_DB-05_dist100_复跑_20261208.md`。

**已完成**：
- ✅ **backend/ FastAPI 骨架跑通**（E2E 20 项全通过）：JWT鉴权、多用户隔离、文件即真源、落盘读回、路径穿越防护、C89隐藏标记、task step级checkpoint
- ✅ **目录重排完成**：novel_engine_local→engine/ + library/；workbench→workbench-legacy；_refs 436MB 移出工作区到 `D:\AI sandbox\dsh-sandbox\novel-research\`
- ✅ **三个参考项目精读落盘**（`docs/research/_ui_refs/`）：ainovel-cli架构精读、Shotwise架构精读、AI-Novel源码学习

**当前主线（按顺序）**：
1. **frontend/ React+TS+Vite 骨架** ← 正在做
   - **2026-12-07 UI-01 被否，回滚**：书脊工作台/靛青纸暂停，恢复 UI-01 前旧版（暖纸、顶栏模式条、左目录树、右侧 AI 条件栏）。当前交付以 `dist82` 复原构建为准，`dist81` 是废案。
   - 设计 token 沿用纸感暖色（`--paper/--ink/--line/--accent`），不吃 Admin 模板的管理系统味
2. 按业务域逐个迁功能：books → chapters → assets → outlines → production → review
3. 鉴权前端（登录页）+ 多用户
4. Docker 部署（Dockerfile.backend / frontend / docker-compose.yml）
5. 迁移完成后归档 workbench-legacy

**UI 硬指标（仍然有效）**：
- **impeccable 可用了**。跑法：`$env:IMPECCABLE_BIN="$env:USERPROFILE\.impeccable\bin\0.1.32\impeccable-windows-x64.exe"` 然后 `& "$env:USERPROFILE\.dsh\skills\impeccable\scripts\impeccable.cmd" detect <file|url>`
- 引擎命令只有 `detect`/`taste`/`context`/`world`/`foundations`/`health`
- 旧页面 detect 0 anti-patterns；新前端建立后须重新达标
- **教训**：改 UI 前先跑 `detect` 拿数据，不要凭感觉

**布局硬指标（2026-12-07 UI-01 被否后，回滚口径）**：
- **以 UI-01 前的 `dist80` 为视觉基线**：顶栏 56 + 模式条、左目录树（1440 下约 320）、正文纸面、右 AI 条件栏（写作态 0）、底栏 32；暖米白 + 墨绿。
- **禁止**继续落书脊 56 / 靛青纸 / 底部墨条 / 顶栏去模式条；这些是 UI-01 被否内容，不要再改回去。
- **H1/H2/H3/M1 去品牌留痕保留**，不随 UI 回滚撤销；M2 靛青纸作废，回退暖纸。
- `scripts/check_brand_terms.py` 是防回归门禁，**不删**；`--mode source` 构建前、`--mode dist` 打包后各跑一次。当前仍只是脚本，尚未接进构建，接入口单独做。
- **有效 UI 回滚基线**：`temp/20261207_ui81/restore/dist82_frontend_snapshot_20261207/`（dist82 复原源码 + README）；旧 `WorkspacePage.restore.tsx` 是缺定义的残缺件，禁止再用。完整回滚构建在 `_archive/builds/dist82_20261207/`。
- **对外交付只发 exe**（用户 2026-12-07 口径）：只有进包内容算产品风险；`workbench-legacy` / `docs` / `temp` 不进包，不算低危，算仓库卫生。发布前必须过 `--mode dist` 品牌门禁。
- 回滚后必须给 1440×900、1280×800、1024×768 三档截图，并与 `dist80` 同尺寸对照；不凭感觉。

**参考项目位置（不进工作区）**：`D:\AI sandbox\dsh-sandbox\novel-research\`
- `ainovel-cli` — 确定性Engine+Route决策表、Writer固定工具顺序、step级checkpoint、卷弧双层滚动规划、七维评审
- `shotwise` — **FastAPI生产级范本**：lib/server分层、alembic、JWT、pytest五级、import-linter、Windows事件循环补丁
- `AI-Novel-Writing-Assistant` — React+TS+Tailwind前端、129篇wiki、DESIGN_SYSTEM精确布局数字、低边框视觉规则
- `assistant-ui` — AI会话流/CoT折叠交互
- `biz-novel-studio` / `distill` — 早期参考

**✅ skill 加载已解决（2026-11-30 实测）**：
- **唯一生效位置：`~/.dsh/skills/`**（`skill-filesystem` 的 `user-dsh` 根）。放进去立刻生效，不用重启。
- **不生效**：项目级 `.agents/skills`、`.dsh/skills`、`~/.agents/skills`（实测三个都扫不到）。
- 红队的 `~/.dsh/redteam/skills/` 是**另一套 provider**，与 DSH 的无关。
- **调用名取 SKILL.md 的 frontmatter `name`，不是目录名**（如 `taste-skill` 目录 → `design-taste-frontend`）。
- 已接入 8 个：`design-taste-frontend` / `impeccable` / `emil-design-eng` / `frontend-design` / `canvas-design` / `theme-factory` / `skill-creator` / `webapp-testing`。
- 完整答案见 `_archive/legacy_20261206/_skills_20261130/加载机制答案.md`。`.agents/skills/` 只留 hallmark+workbench-ui（gate.ps1 靠文件路径引用，不走 catalog）。

---

## 七、临时产物与清理（2026-12-05 立）

- **中间过程产物一律放 `temp/<YYYYMMDD>_<任务名>/`**：截图、日志、调试脚本、一次性导出、试跑数据、旧构建、对比图、中间报告，都不许落在项目根、`docs/reviews/`、桌面或 D 盘根目录。
- **只有最终交付、验收证据、回执、标准/口径/台账**可以进 `docs/` 或对应正式目录。正式目录里的文件必须能回答“它交付了什么”。
- **`temp/` 默认可清理**：任务结束 24 小时后由下一个 Agent 清理；需要保留的必须升级为正式交付，并在台账登记。
- **判断保留价值只看两条**：是否被代码/文档引用；是否已登记为最终交付/验收证据。答不出就不算保留价值。
- **旧版本安装包/构建目录、旧 UI 截图、一次性审查脚本**默认按垃圾处理；不要用“以后可能有用”拒绝清理。

## 八、与全局 AGENTS.md 的分工

- **本文件**：项目特定的东西（这个系统是什么、什么库在哪、踩过什么坑）
- **`~/.dsh/AGENTS.md`**：跨项目通用铁律（DSH 操作、Windows 环境、通用工作方式）

## 九、根目录白名单（2026-12-06 立）

根目录只允许这些目录：

- 产品代码：`backend/` `frontend/` `engine/`
- 数据/语料：`corpus/` `library/` `storage/`
- 文档/脚本：`docs/` `scripts/` `workbench-legacy/`
- 过程：`temp/`（24 小时可清）
- 归档：`_archive/`（只进不出，不被代码引用）
- 打包：`_poc_exe/`（只放打包源码、spec、图标、当前 dist；旧 dist/_old 一律删）
- 配置：`.agents/` `.git/` `.env` `.env.example` `.gitignore` `AGENTS.md` `README.md` `docker-compose.yml`

**过渡保留：无。** 第六、七轮演示与修复证据已全部归档到 `_archive/e2e_20261206/`；根目录不得再出现 `_e2e_*`。演示/修复 Agent 必须在开工前声明证据根和临时根，收尾时删除临时目录并提交清理清单；根目录残留 `_e2e_*` 直接判验收不合格。

禁止在根目录新出现：

- `_e2e_*`：验收证据统一进 `_archive/e2e_<日期>/`；正在跑的一轮可临时留在根，任务结束 24 小时内归档。
- `_ui_rework_*`：UI 过程产物进 `temp/` 或 `_archive/ui_<日期>/`；不要把截图交付堆在根。
- `_assets/`、`06_日志/`、`_r3_shot/`、`_skills/`：历史目录已归档/清理，不再新建。
- 任何 `debug_*`、`verify_dist*`、`test_*` 一次性脚本：进 `temp/<日期>_<任务>/scripts/`，不落根目录。

项目级规则只维护 `AGENTS.md`。`CLAUDE.md` 不复制同一套规则，避免双份漂移；如某个工具只认 `CLAUDE.md`，只放一行指针指向 `AGENTS.md`。

## 十、上线前门禁（2026-12-06 立，未收尾）

到上线/发版收尾时，必须逐项完成 `docs/notes/上线前检查清单_20261206.md`，缺一项都不能说“可上线/可发版”：

1. 前端清理无效代码；字体逐项确认可商用，删掉无授权/不用字体。
2. 后端删除或关闭废弃测试/调试路由，检查危险接口权限。
3. 保留函数补中文注释；一次性/废弃代码优先删，不补垃圾注释。
4. 扫描 Python/npm/打包产物 License，限制性许可证看原文。
5. 依赖/安装包/密钥做漏洞与凭证扫描，High/Critical 必须修复或书面接受。

**AI 可以执行扫描和修复，但必须人工复核签字；AI 自检通过不等于可上线。**

