/**
 * Python 任务执行器（Host 半）。
 *
 * 小说生产一步要跑 5-20 分钟，绝不能让 HTTP 请求挂着等。所以：
 *   start() 立刻返回 jobId，进程在后台跑；
 *   status(jobId) 轮询进度、拿增量日志；
 *   进程 stdout 逐行解析成结构化事件（脚本里打 __NOVEL__ {json} 的行）。
 *
 * 只用 node: 内置模块 —— profile 里装的 bundle 从 profile 解析，
 * 引不到 @deepseek-ai 的运行时包。
 */
import { spawn } from 'node:child_process'
import { EventEmitter } from 'node:events'
import fs from 'node:fs'
import path from 'node:path'

/** 脚本用这一行前缀上报结构化进度，例如：
 *    __NOVEL__ {"step":"write","percent":50,"message":"正文已生成"}
 * 其余 stdout 原样收进日志。 */
const EVENT_PREFIX = '__NOVEL__'

let seq = 0

export class JobRunner extends EventEmitter {
  /**
   * @param {object} options
   * @param {string} options.python python 解释器绝对路径
   * @param {string} options.cwd 工作目录（novel-api 所在处）
   * @param {string} [options.stateDir] 任务状态落盘目录（Host 重启后能认领）
   * @param {(m: string, e?: unknown) => void} [options.log]
   */
  constructor(options) {
    super()
    this.python = options.python
    this.cwd = options.cwd
    this.stateDir = options.stateDir
    this.log = options.log ?? (() => {})
    /** @type {Map<string, any>} */
    this.jobs = new Map()
    this.keepFinished = 30
    this._restore()
  }

  // ---------------------------------------------------------------- 持久化
  //
  // 只落「已结束」的任务快照，不落运行中的：Host 重启后子进程已经没了，
  // 把一个 running 状态恢复出来只会让界面永远转圈。运行中的任务在重启时
  // 标记为 interrupted，让用户看见「上次被打断了」而不是「还在写」。

  _statePath() {
    return this.stateDir ? path.join(this.stateDir, 'jobs.json') : null
  }

  _restore() {
    const p = this._statePath()
    if (!p || !fs.existsSync(p)) return
    try {
      const raw = JSON.parse(fs.readFileSync(p, 'utf8'))
      for (const job of Array.isArray(raw) ? raw : []) {
        if (!job?.id) continue
        if (job.status === 'running') {
          job.status = 'interrupted'
          job.error = 'Host 重启，任务已中断'
          job.finishedAt = job.finishedAt ?? Date.now()
        }
        // 日志不至于无限长：恢复时只留尾部
        if (Array.isArray(job.log) && job.log.length > 400) job.log = job.log.slice(-400)
        this.jobs.set(job.id, job)
      }
      if (this.jobs.size) this.log(`已恢复 ${this.jobs.size} 条历史任务`)
    } catch (error) {
      this.log('任务状态恢复失败（忽略）', error)
    }
  }

  _persist() {
    const p = this._statePath()
    if (!p) return
    try {
      fs.mkdirSync(path.dirname(p), { recursive: true })
      const all = [...this.jobs.values()]
      // 只留最近的若干条，避免文件无限膨胀
      const keep = all.slice(-this.keepFinished - 10)
      fs.writeFileSync(p, JSON.stringify(keep, null, 1), 'utf8')
    } catch (error) {
      this.log('任务状态落盘失败（忽略）', error)
    }
  }

  /** 原始输出落盘到 <bookRoot>/.logs/<jobId>.log（完整、无截断）。
   *
   * 为什么单独一份：内存里的 job.log 只留最近 600 行（防爆），界面也
   * 只渲染尾部 200 行。但「跑完想知道第 3 步到底报了什么」必须能翻全量，
   * 所以磁盘留完整把 stdout/stderr 原样写下来。
   *
   * bookRoot 由 meta 传进来（Host 不知道当前是哪本书，service 知道）。
   */
  _appendRawLog(job, text) {
    const dir = job.logDir
    if (!dir) return
    try {
      fs.mkdirSync(dir, { recursive: true })
      fs.appendFileSync(path.join(dir, `${job.id}.log`), text, 'utf8')
    } catch (error) {
      // 落盘失败不影响任务本身
      this.log('日志落盘失败（忽略）', error)
    }
  }

  // ------------------------------------------------------------------ 执行

  /**
   * 启动一个 Python 动作。
   * @param {string} action novel_api.py 的动作名
   * @param {string[]} args 追加的 CLI 参数
   * @param {{label?: string, logDir?: string}} [meta]
   * @returns {{id: string}}
   */
  start(action, args = [], meta = {}) {
    const id = `job_${Date.now().toString(36)}_${(seq++).toString(36)}`
    const job = {
      id,
      action,
      label: meta.label ?? action,
      args,
      logDir: meta.logDir ?? null,
      status: 'running',
      startedAt: Date.now(),
      finishedAt: null,
      percent: 0,
      step: '',
      message: '',
      log: [],
      error: null,
    }
    this.jobs.set(id, job)
    this._persist()
    this.emit('job', job)

    let child
    try {
      child = spawn(this.python, ['-u', path.join(this.cwd, 'novel_api.py'), action, ...args], {
        cwd: this.cwd,
        windowsHide: true,
        env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      })
    } catch (error) {
      job.status = 'failed'
      job.error = `无法启动 Python: ${error instanceof Error ? error.message : String(error)}`
      job.finishedAt = Date.now()
      this._persist()
      return { id }
    }

    const pushLine = line => {
      const text = line.replace(/\r$/, '')
      if (!text.trim()) return
      if (text.startsWith(EVENT_PREFIX)) {
        // 结构化进度行：更新百分比/步骤，不进日志（避免污染）
        try {
          const evt = JSON.parse(text.slice(EVENT_PREFIX.length))
          if (typeof evt.percent === 'number') job.percent = evt.percent
          if (typeof evt.step === 'string') job.step = evt.step
          if (typeof evt.message === 'string') job.message = evt.message
          this.emit('update', job)
        } catch {
          job.log.push({ at: Date.now(), text })
        }
        return
      }
      job.log.push({ at: Date.now(), text })
      if (job.log.length > 600) job.log = job.log.slice(-600)
      // 从常见进度字样里猜百分比，让状态面板有东西可显示
      const m = text.match(/\[(\d+)\/(\d+)\]/)
      if (m) {
        const cur = Number(m[1])
        const total = Number(m[2])
        if (total > 0) job.percent = Math.min(99, Math.round((cur / total) * 100))
        job.step = text.replace(/^.*?\[/, '[').slice(0, 80)
      }
      this.emit('update', job)
    }

    let buffer = ''
    const onData = chunk => {
      const text = chunk.toString('utf8')
      buffer += text
      // 原始输出同时落盘：界面只看尾部 200 行，但磁盘上要留完整的，
      // 否则跑完重启/刷新就查不到中间过程了。
      this._appendRawLog(job, text)
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) pushLine(line)
    }
    child.stdout?.on('data', onData)
    child.stderr?.on('data', onData)

    const finish = (status, error) => {
      if (job.status !== 'running') return
      if (buffer.trim()) pushLine(buffer)
      buffer = ''
      job.status = status
      job.error = error ?? null
      job.finishedAt = Date.now()
      if (status === 'done') job.percent = 100
      this._persist()
      this.emit('job', job)
      this.log(`任务 ${id} ${status}${error ? `: ${error}` : ''}`)
    }

    child.on('error', error => finish('failed', error.message))
    child.on('close', code => {
      finish(code === 0 ? 'done' : 'failed', code === 0 ? null : `退出码 ${code}`)
    })

    job._child = child
    return { id }
  }

  /** 中途停止（用户点「取消」）。 */
  cancel(id) {
    const job = this.jobs.get(id)
    if (!job || job.status !== 'running') return { ok: false, reason: '任务不在运行中' }
    try {
      // Windows 上没有优雅的 SIGTERM：直接 kill 子进程树
      job._child?.kill('SIGKILL')
    } catch {
      /* ignore */
    }
    job.status = 'cancelled'
    job.finishedAt = Date.now()
    this._persist()
    this.emit('job', job)
    return { ok: true }
  }

  /**
   * 查任务状态。
   * @param {string} [id] 省略时返回最近任务列表
   * @param {number} [sinceLogCount] 只返回该下标之后的日志（增量拉取）
   */
  status(id, sinceLogCount = 0) {
    if (!id) {
      const list = [...this.jobs.values()]
        .sort((a, b) => b.startedAt - a.startedAt)
        .slice(0, 20)
        .map(job => this._public(job, true))
      return { jobs: list }
    }
    const job = this.jobs.get(id)
    if (!job) return null
    const from = Math.max(0, Number(sinceLogCount) || 0)
    const slice = job.log.slice(from)
    return {
      ...this._public(job, true),
      log: slice,
      logCursor: job.log.length,
    }
  }

  _public(job, withMeta) {
    const base = {
      id: job.id,
      action: job.action,
      label: job.label,
      status: job.status,
      percent: job.percent,
      step: job.step,
      message: job.message,
      startedAt: job.startedAt,
      finishedAt: job.finishedAt,
      error: job.error,
    }
    if (withMeta) base.logCount = job.log.length
    return base
  }
}
