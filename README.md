# MoAn · 墨案 — AI 小说创作工作台

单机优先的中文长篇小说创作系统：**正文是文件真源，AI 只出草稿，人确认才落地**。

**当前定位（2026-12-21，验证中）**：多节点拆分导致连贯性丢失（自动出稿盲评 3.5–5.5 分），而马良单 Agent 同题一次成稿得 8.0 分——根因定位为"生成拓扑"，正在做单脑自规划 + 一次成稿的对照实验（阶段AL）。编辑器侧已有「一致性捉虫」（数字自洽、钱流权责、专名归属、整句重复，P2 提示不阻断）作为辅助能力。最终产品定位待对照实验盲评结果确定。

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

内测阶段：单机版可用（Windows exe / Web），SaaS 未就绪。
已知限制：单次在途 LLM HTTP 调用不能真正中断；worker 超时只标记失败不杀线程；Postgres / 租户隔离 / 计费未做。

## 许可

Apache License 2.0（见 [LICENSE](LICENSE)）。

开放源码供学习与二次开发；**研究语料（`corpus/`）、用户书稿（`library/`）、运行时数据（`storage/`）均不随仓库分发**，需自行准备。项目内的对标研究档案仅记录方法学，不含也不分发任何第三方作品的原文或产出。
