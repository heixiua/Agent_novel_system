# MoAn · 墨案 — AI 小说创作工作台

单机优先的中文长篇小说创作系统：**正文是文件真源，AI 只出草稿，人确认才落地**。

**当前定位（2026-12-22，正式 C3 人机协同）**：这是一个**人机协同写作工具**——AI 负责出带 P2 提示的底稿，人负责审美判断与定稿。草稿默认不能自动进正文：未过审稿走 `human_ok` 人工放行闸口（章节状态记 `review/未过审`），过审稿才 `sealed`；采纳前的「责编终审」4 条固定勾选（人物生死/状态、关键因果翻转、物理常识、反派退场）不强制阻断，但会写入草稿 meta 留痕。

**D 降级为题材加成**：有垂直蒸馏语料的题材（如历史权谋）文字质感更好，但**不承诺无人值守成稿质量**——换题验证中即使带全套历史权谋语料，新题两稿盲评仍只有 6.8 / 4.2，证明语料解决不了"姐变哥"式的事实下限问题。

**一致性捉虫是给人用的定位器，不是自动修复**：数字/钱流/专名/复读/跨场状态账本全部只记为 P2 提示（不阻断采纳、不改正文）；编辑器把能定位到正文的提示画成克制旁注，位置/道具瞬移交给旁注自动标，人物生死状态、因果翻转、物理常识、反派退场仍由人眼终审兜底。

## 新用户主路径（只走这一条）

`onebrain` 单脑一次成稿 → 编辑器显示 P2 旁注（跨章复读 / 跨场状态 / 卡内拍落地 / 新硬事实）→ 采纳前「责编终审」4 条勾选留痕 → `human_ok` 人工放行进正文（状态 `review/未过审`；过审才 `sealed`）。5 分钟走通见 [最小演示：5 分钟主路径](docs/release/最小演示_5分钟主路径.md)。

开源单机版默认免登录（`MOAN_NO_LOGIN=1`），也不预置任何厂商模型：首次使用在「设置 → 自定义模型」填自己的 BaseURL / 模型 ID / API Key，或登录网页版 AI 通道（DeepSeek / Kimi / 通义千问 / 智谱清言）与豆包 CLI 扫码；未选模型时不会偷调任何 Key。

## 当前难点与能力上限（试出来的，不是拍脑袋定的）

同一把尺子做 ChatGPT / Gemini 多轮盲评，BA v12 卡之后连续三章（Ch5 / Ch6 / Ch7）得分 **7.0 / 6.5 / 6.5，全部「修改后签」**。三章的硬伤各错一套，且全部集中在**跨章信息、物证、行动目标连续性**：

- Ch5：49 元交易来源、实付差 5 分、办公室重复出入；
- Ch6：麻六「没听见」的信息链、老滚筒衣服消失、交底顺序、烟盒纸/锡纸混称；
- Ch7：牛皮纸信封→裤子+本子的物证断裂、行动目标转向无过渡、主题句复读。

**核心难点不是文笔，也不是模型不够强，而是单脑一次成稿管不住全章长距离状态**：一个 writer 调用在同一上下文里能握住总纲、5 拍和口气，写出 7–8 分单章；但 2500–3500 字里「谁知道了什么、东西在谁手里、上次约定了什么」仍会漂移。卡 → 正文的强绑定也不够：卡面写了阻力/钩子/3 件事，正文仍会超字数、漏拍、自己引入未登记设定（「备用钥匙」「第21章」）或临时新增工具破局。

**机检有固有边界**：数字/钱流/专名/复读/跨场状态账本能确定性抓，但「物证关系、谁知道什么、交易步骤是否按约定执行」是语义级，机检抓不到。曾有 style_check 全绿但实读判定「逻辑漏洞」的先例，所以本项目的铁律是 **T2 机检绿灯 ≠ 好文章**，扩检测器只会打地鼠。防失忆/防重复/防矛盾必须代码级闭环（生成前算清单注入、生成后提取校验），不靠 AI 自觉；质量约束写成代码能算的量（T7）。

**结论（能力上限）**：单脑 AI 出 **6.5–7.0「修改后签」底稿 + P2 旁注定位 + 人眼终审修 3–5 处 → 7.5+**。不承诺无人值守顺产，也不宣称达标；C1 文字质量稳定 7.0–7.5，C3 叙事连续性稳定 5.0–6.0。完整盲评轨迹见 [系统上限与当前难题](docs/release/系统上限与当前难题_20261225.md)。

## 实验区：试过什么、放弃了什么（都在 git 历史里，代码保留供复盘）

| 试过的路线 | 实测 | 结论与放弃原因 |
|---|---|---|
| 多节点拆分（plan → events → narration → composer） | 盲评 3.5–5.5 | **放弃**：节点间信息衰减，道具瞬移、时间硬跳，成扁平日志拼接 |
| AM 外化 5 拍 + 定向返工 / AQ 复读拦截 / AN | AM 6.5 / AQ 5.5 | **放弃**：打地鼠，压掉「咽回」又冒出「怕…所以…」，语义级问题靠返工约束治不了 |
| 垂直蒸馏语料 D 路线（历史权谋全套语料） | 换题两稿 6.8 / 4.2 | **降级为题材加成**：同题材文字质感更好，换题即失效，语料补不了「姐变哥」式事实下限 |
| `production` 轮 A / `scene_sim` · MiroFish 沙盘 | 仅实验 | **不作为默认入口**：流程重、收益未证，保留作脑暴素材 |
| 自研单页（`workbench/index.html` 2234 行 + 手写 HTTP server） | 可跑不可交付 | **重写**：无构建、无模块、无鉴权、无多用户，无法交付给别人用；2026-11-30 升级为 FastAPI + React/TS/Vite |
| UI-01 书脊工作台 / 靛青纸 / 底部墨条 | 视觉评审被否 | **回滚**：恢复 UI-01 前的暖纸 + 墨绿、顶栏模式条、左目录树、右 AI 条件栏 |
| 预置厂商模型清单 + 强登录门禁 | — | **移除**：开源单机版默认免登录，模型下拉为空，由用户自配或登录网页版通道，不偷用开发者 Key |

**保留的实验资产**（不删、不接默认链路）：`scene_sim_service.py` / `scene_sim/`、`am_service.py`（AM/AN/AQ）、`production_mode_service.py`、`workbench-legacy/`、多节点 `scene_plan/character/composer`、WorkBuddy 登录态与 LRU 轮转。它们记录了「为什么不走这条路」，也是后续产品化（沙盘脑暴器、扫码登录）的素材。

架构升级的决策与迁移路径见 [架构升级：自研单页 → 可部署产品](docs/architecture/架构升级_自研单页到可部署产品_20261130.md)。

---

## 仓库里有什么

```
backend/        FastAPI + SQLAlchemy(async) + SQLite，JWT 鉴权、多用户隔离
  lib/          配置 / 模型 / 路径安全（safe_join）
  server/       HTTP 层：routers 按业务域，services 业务服务
  tests/        单元 / 集成 / E2E（pytest）
frontend/       React 19 + TypeScript + Vite + Tailwind
  src/api/      统一 fetch 封装与错误规范化
  src/features/ 书架 / 写作台 / 设定 / 章纲 / 生产 / 审查 / 会话
engine/         Python 引擎：门禁、路径出口(paths.py)、机检、离线 CLI 审计脚本
  roles/        3 份「会话级 XX 岗 SKILL.md」离线 CLI 角色归档；**backend 运行期不引用**
  config/       providers.json 等运行配置（唯一真源）
docs/           架构、部署、审查与决策记录
workbench-legacy/  旧单页实现（归档留档，不再维护）
_poc_exe/       打包脚本（PyInstaller spec + NSIS 安装器），产物不入库
```

配套目录（**不入库**，见 `.gitignore`）：

- `library/` — 用户书稿（正文 / 章纲 / 设定 / 素材），文件即真源
- `storage/` — 运行时数据（SQLite、备份、版本）
- `corpus/` — 研究语料
- `docs/research/` — 第三方站点研究产物

## 跑起来

后端：

```powershell
cd backend
python -m venv .venv
# 源码以 pyproject.toml 为依赖真源（无 requirements.txt）；requirements.lock 是实测冻结快照
.venv\Scripts\pip install -e .
.venv\Scripts\python -m uvicorn server.app:app --host 127.0.0.1 --port 8770
```

> 需要可复现的精确版本时用 `pip install -r requirements.lock`（由本仓 venv `pip freeze` 生成，Python 3.13）。

前端：

```powershell
cd frontend
pnpm install       # 真源是 pnpm-lock.yaml，勿用 npm（会另生成 package-lock 造成漂移）
pnpm dev           # 开发服务器，/api 代理到后端
pnpm typecheck
pnpm build
```

打包 Windows 单机版：

```powershell
cd _poc_exe
python -m PyInstaller --noconfirm --clean --distpath distNN shell_v3.spec
makensis /DDIST_DIR=distNN installer.nsi
```

## 设计原则（写代码前先看）

1. **文件即真源**：正文、章纲、设定都落文件；DB 只存索引 / 状态 / 用户 / 任务。
2. **prompt 不内联**：产品级 prompt 在 `engine/roles/`、`backend/server/prompting/`，注册制取用，改必升版本。
3. **长任务进任务系统**：`tasks` 带 step 级 checkpoint（plan / draft / check / commit），可取消、可续跑。
4. **路径必须 safe_join**：所有接受用户路径的接口防穿越。
5. **所有写操作读回验证**：写完再读一遍比对，不信任 API 返回的 ok。
6. **默认不自作主张**：生成只出草稿 + 质检报告，进正文必须人点「采纳」。

## 当前状态

内测阶段：单机版可用，提供两种交付形态由用户自选——

- **安装版**：`MoAn-Setup-0.1.0.exe`，装完双击桌面快捷方式开内嵌桌面窗口，数据在 `%LOCALAPPDATA%\MoAn`；
- **免安装便携网页版**：`MoAn-Portable-Web-0.1.0.zip`，解压后双击「启动墨案-便携网页版.cmd」，程序自动打开系统默认浏览器，数据留在便携目录 `data/`，不写注册表、不需管理员权限。

两者共用同一份 `MoAn.exe` 打包产物（网页版通过 `MOAN_WEB_MODE=1` 切换），只是入口不同；SaaS 未就绪。
已知限制：单次在途 LLM HTTP 调用不能真正中断；worker 超时只标记失败不杀线程；Postgres / 租户隔离 / 计费未做。

## 许可

Apache License 2.0（见 [LICENSE](LICENSE)）。**商用需署名**：以商业形式分发、部署或基于本项目提供服务的，须在「关于」页、文档或分发说明中保留并署名「基于墨案 MoAn 开发」，并保留 [NOTICE](NOTICE) 与 LICENSE（详见 NOTICE）。

开放源码供学习与二次开发；**研究语料（`corpus/`）、用户书稿（`library/`）、运行时数据（`storage/`）均不随仓库分发**，需自行准备。项目内的对标研究档案仅记录方法学，不含也不分发任何第三方作品的原文或产出。上游组件（`backend/webai2api/`）来源与 MIT 许可见 [backend/webai2api/LICENSE](backend/webai2api/LICENSE)。
