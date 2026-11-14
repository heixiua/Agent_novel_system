/**
 * dsh-novel-studio — Host 半。
 *
 * 提供三件事：
 *   1. 一条认证过的 Fetch 路由 /api/novel-studio，浏览器半只跟它说话；
 *   2. Python 任务执行器（长任务不阻塞请求，进度增量拉取）；
 *   3. 定位 novel_api.py + 解释器（可配置，缺失时给出可读的报错而不是崩溃）。
 *
 * 只依赖 node: 内置模块 —— profile 里装的 bundle 从 profile 解析，
 * 引不到 @deepseek-ai 的运行时包。
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRoute, API_PATH } from './lib/api.js'
import { JobRunner } from './lib/jobs.js'
import { NovelService } from './lib/service.js'
import { registerNovelTools } from './lib/novel-tools.js'

export const name = 'novel-studio'

/**
 * 只要 connection：HTTP 载体是硬需求，其余能力全部软依赖。
 * 不要随手往这里加 'timer'/'agents' —— session-suite 加过，导致每次
 * tick 都 'cannot get property "timer" without inject' 把 Host 打崩。
 */
export const inject = ['connection']

/**
 * @param {any} ctx
 * @param {any} [config] cordis.patch.yml 里的 row config
 */
export function apply(ctx, config = {}) {
  const log = (message, error) => {
    if (error) ctx.logger?.warn?.(`[novel-studio] ${message}`, error)
    else ctx.logger?.info?.(`[novel-studio] ${message}`)
  }

  // ---- 定位脚本与解释器 ----------------------------------------------
  //
  // novelRoot 指向含 novel_api.py / book_snapshot.py 的目录。
  //
  // 2026-11-11 仓库合并：git 根从 repo/ 上提到 Agent_novel_system/，
  // 目录结构变成扁平（01_代码/tool_scripts/ 直接在根下，不再有 repo/ 这一层）。
  // 这里同步改默认值，否则插件启动就找不到脚本。
  const novelRoot = path.resolve(
    config.novelRoot ?? 'D:/桌面/xdf/Agent novel/Agent_novel_system/01_代码/tool_scripts',
  )
  const pythonPath = path.resolve(
    config.pythonPath ?? 'D:/桌面/xdf/Agent novel/Agent_novel_system/.venv/Scripts/python.exe',
  )
  const stateDir = path.join(
    process.env.DSH_HOME ?? path.join(os.homedir(), '.dsh'),
    'storages',
    'dsh-novel-studio',
  )

  const problems = []
  if (!fs.existsSync(path.join(novelRoot, 'novel_api.py'))) {
    problems.push(`找不到 novel_api.py（novelRoot=${novelRoot}）`)
  }
  if (!fs.existsSync(pythonPath)) {
    problems.push(`找不到 Python 解释器（pythonPath=${pythonPath}）`)
  }
  for (const p of problems) log(`配置问题：${p}`)

  const jobs = new JobRunner({ python: pythonPath, cwd: novelRoot, stateDir, log })
  const service = new NovelService({
    ctx,
    novelRoot,
    pythonPath,
    jobs,
    log,
    config,
    problems,
  })

  ctx.effect(
    () => ctx.connection.fetch.register(createRoute(service, { log })),
    'novel-studio: http route',
  )
  log(`http route ready at ${API_PATH} (novelRoot=${novelRoot})`)

  // ---- 注册会话工具（2026-11-11 架构纠偏）------------------------------
  //
  // 这一层是本次架构改造的核心：**插件不发起任何 LLM 请求**，
  // 只注册工具让 DSH 会话自己读写资产。会话自带上下文压缩与长期记忆，
  // 插件只做 IO。
  //
  // tools 是软依赖（和 session-suite 注册 memory 工具一样用 ctx.get），
  // 不要往 inject 里加 'tools' —— inject 是硬依赖，缺了会阻止插件加载。
  try {
    const tools = ctx.get?.('tools')
    if (tools?.register) {
      const disposeTools = registerNovelTools(tools, {
        pythonPath,
        toolDir: novelRoot,
        log,
      })
      ctx.effect(() => disposeTools, 'novel-studio: session tools')
      log('会话工具已注册（novel_snapshot / save_chapter / …）')
    } else {
      log('tools 服务不可用，跳过工具注册（插件 UI 仍可正常使用）')
    }
  } catch (e) {
    log('注册会话工具失败（不影响 UI）', e)
  }
}
