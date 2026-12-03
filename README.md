# MoAn · 墨案 — AI 小说创作工作台

单机优先的中文长篇小说创作系统：**正文是文件真源，AI 只出草稿，人确认才落地**。
不是"一键生成小说"的玩具，而是把「不丢稿、不崩设定、可审计」当硬约束的写作工作台。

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
engine/         Python 引擎：门禁、角色 prompt、装配、机检、审计脚本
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
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn server.app:app --host 127.0.0.1 --port 8770
```

前端：

```powershell
cd frontend
npm install
npm run dev        # 开发服务器，/api 代理到后端
npm run typecheck
npm run build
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

私有项目，未经作者许可请勿分发。
