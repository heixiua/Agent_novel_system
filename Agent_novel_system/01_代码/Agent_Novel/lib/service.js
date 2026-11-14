/**
 * NovelService — 动作分发层。
 *
 * 每个 action 对应浏览器半的一个按钮/一次刷新。规律：
 *   - 读操作（status/chapters/read/books/rules）同步跑 Python，几秒内返回；
 *   - 写操作（outline/write/check/pipeline/initBook）交给 JobRunner，
 *     立刻返回 jobId，界面靠 jobStatus 轮询进度。
 *
 * 为什么读操作也走 Python 而不是在这里读文件：状态、伏笔风险、章节定位
 * 全都有业务逻辑（哪些是现行事实、风险阈值、草稿还是定稿），在 JS 里重写
 * 一遍必然与命令行版本漂移。所有判断只有一份实现。
 */
import { execFile } from 'node:child_process'
import path from 'node:path'

const READ_TIMEOUT_MS = 60000

export class NovelService {
  constructor(options) {
    this.novelRoot = options.novelRoot
    this.pythonPath = options.pythonPath
    this.jobs = options.jobs
    this.log = options.log
    this.problems = options.problems ?? []
    this.config = options.config ?? {}
  }

  /** 跑一次同步的 novel_api 读动作，解析 JSON。 */
  _call(args) {
    return new Promise((resolve, reject) => {
      const child = execFile(
        this.pythonPath,
        ['-X', 'utf8', 'novel_api.py', ...args],
        {
          cwd: this.novelRoot,
          timeout: READ_TIMEOUT_MS,
          maxBuffer: 12 * 1024 * 1024,
          env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
          windowsHide: true,
        },
        (error, stdout, stderr) => {
          if (error && !stdout) {
            // 2026-11-11：不要把 execFile 的原始 message 甩给界面 ——
            // 它形如 "spawn D:\...\python.exe ENOENT"，用户看到根本不知道
            // 是什么意思（截图里就出现过这串噪音占据面板顶部）。
            // 按错误码给可操作的说明，细节只写日志。
            const code = error.code || ''
            let hint
            if (code === 'ENOENT') {
              hint = `找不到 Python 解释器或脚本：\n`
                + `  解释器 ${this.pythonPath}\n`
                + `  脚本目录 ${this.novelRoot}\n`
                + `插件配置的路径与实际不符时会出现这个错。改了目录结构后需要重启 DSH。`
            } else if (code === 'ETIMEDOUT') {
              hint = `脚本执行超时（${READ_TIMEOUT_MS}ms）：${args[0]}`
            } else if (code === 'EACCES') {
              hint = `没有执行权限：${this.pythonPath}`
            } else {
              hint = `调用 novel_api 失败（${code || error.message}）`
            }
            this.log?.(`_call 失败 args=${args.join(' ')} code=${code}`,
              new Error(String(stderr || error.message).slice(-500)))
            reject(new Error(hint))
            return
          }
          const text = String(stdout ?? '').trim()
          const start = text.indexOf('{')
          if (start < 0) {
            reject(new Error(`novel_api 没有返回 JSON：${(stderr || text).slice(-400)}`))
            return
          }
          try {
            const parsed = JSON.parse(text.slice(start))
            if (parsed.ok === false) reject(new Error(parsed.error ?? 'unknown error'))
            else resolve(parsed)
          } catch (parseError) {
            reject(new Error(`JSON 解析失败: ${parseError.message}`))
          }
        },
      )
      child.on('error', reject)
    })
  }

  /** 所有可选书名拼成 --book 参数。 */
  _bookArgs(input) {
    const book = typeof input?.book === 'string' && input.book ? input.book : ''
    return book ? ['--book', book] : []
  }

  handlers() {
    return {
      ping: async () => ({
        version: this.config.version ?? 1,
        novelRoot: this.novelRoot,
        pythonPath: this.pythonPath,
        problems: this.problems,
        ready: this.problems.length === 0,
      }),

      // ------------------------------------------------------------ 读
      books: () => this._call(['books']),

      status: input => this._call(['status', ...this._bookArgs(input)]),

      chapters: input => this._call(['chapters', ...this._bookArgs(input)]),

      read: input => {
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        return this._call(['read', ...this._bookArgs(input), '--chapter', String(chapter)])
      },

      rules: input => this._call(['rules', ...this._bookArgs(input)]),

      // 中断残件体检与清理
      health: input => this._call(['health', ...this._bookArgs(input)]),

      // 世界状态：实体 + 关系图谱 + 伏笔关联（只读，不加载向量模型）
      world: input => this._call(['world', ...this._bookArgs(input)]),

      entity: input => {
        const code = typeof input?.code === 'string' ? input.code : ''
        const name = typeof input?.name === 'string' ? input.name : ''
        if (!code && !name) throw new Error('需要 code 或 name')
        const args = ['entity', ...this._bookArgs(input)]
        if (code) args.push('--code', code)
        if (name) args.push('--name', name)
        return this._call(args)
      },

      facts: input => {
        const args = ['facts', ...this._bookArgs(input)]
        if (input?.entity) args.push('--entity', String(input.entity))
        if (input?.limit) args.push('--limit', String(Number(input.limit)))
        return this._call(args)
      },

      // ---------------------------------------------------------- 编辑
      //
      // 所有 edit* 都是同步调用（改一行数据是毫秒级），不进 JobRunner。
      // 后端每个 edit 动作都会先拍快照（保留最近 10 次）。
      editFact: input => {
        const op = String(input?.op ?? '')
        if (!['update', 'add', 'delete'].includes(op)) throw new Error('op 必须是 update/add/delete')
        const entity = String(input?.entity ?? '').trim()
        const attribute = String(input?.attribute ?? '').trim()
        if (!entity || !attribute) throw new Error('实体与属性都不能为空')
        const args = ['edit-fact', ...this._bookArgs(input), '--op', op,
                      '--entity', entity, '--attribute', attribute]
        if (input?.value !== undefined) args.push('--value', String(input.value))
        if (input?.entityType) args.push('--entity-type', String(input.entityType))
        if (input?.category) args.push('--category', String(input.category))
        if (input?.chapter) args.push('--chapter', String(Number(input.chapter)))
        return this._call(args)
      },

      editEntity: input => {
        const op = String(input?.op ?? '')
        if (!['register', 'update'].includes(op)) throw new Error('op 必须是 register/update')
        const args = ['edit-entity', ...this._bookArgs(input), '--op', op]
        if (input?.code) args.push('--code', String(input.code))
        if (input?.name) args.push('--name', String(input.name))
        if (input?.kind) args.push('--kind', String(input.kind))
        if (input?.entityType) args.push('--entity-type', String(input.entityType))
        if (input?.chapter) args.push('--chapter', String(Number(input.chapter)))
        if (input?.attributes) args.push('--attributes', JSON.stringify(input.attributes))
        if (input?.patch) args.push('--patch', JSON.stringify(input.patch))
        return this._call(args)
      },

      editRelation: input => {
        const op = String(input?.op ?? 'upsert')
        const args = ['edit-relation', ...this._bookArgs(input), '--op', op]
        if (op === 'delete') {
          if (!input?.code) throw new Error('删除关系需要 code')
          args.push('--code', String(input.code))
        } else {
          const from = String(input?.from ?? '').trim()
          const to = String(input?.to ?? '').trim()
          const relation = String(input?.relation ?? '').trim()
          if (!from || !to || !relation) throw new Error('from/to/relation 都不能为空')
          args.push('--from-name', from, '--to-name', to, '--relation', relation)
          if (input?.chapter) args.push('--chapter', String(Number(input.chapter)))
        }
        return this._call(args)
      },

      editForeshadow: input => {
        const code = String(input?.code ?? '').trim()
        if (!code) throw new Error('需要伏笔编号')
        if (!input?.patch || !Object.keys(input.patch).length) throw new Error('没有要改的字段')
        return this._call(['edit-foreshadow', ...this._bookArgs(input),
                           '--code', code, '--patch', JSON.stringify(input.patch)])
      },

      // 快照列表 / 复原
      snapshots: input => this._call(['snapshots', ...this._bookArgs(input)]),

      restore: input => {
        const stamp = String(input?.stamp ?? '').trim()
        if (!stamp) throw new Error('需要快照 stamp')
        return this._call(['restore', ...this._bookArgs(input), '--stamp', stamp])
      },

      // ------------------------------------------------------ 书管理
      // 切换会真的改 active_book.json（影响命令行与所有脚本），不只是切视图
      switchBook: input => {
        const name = String(input?.name ?? '').trim()
        if (!name) throw new Error('需要书名')
        return this._call(['switch-book', '--name', name])
      },

      // 删除：需要 confirm 名完全一致；默认进回收站而非真删
      deleteBook: input => {
        const name = String(input?.book ?? input?.name ?? '').trim()
        const confirm = String(input?.confirm ?? '').trim()
        if (!name) throw new Error('需要书名')
        if (confirm !== name) throw new Error(`确认名不匹配：请完整输入「${name}」`)
        const args = ['delete-book', '--book', name, '--confirm-name', confirm]
        if (input?.purge) args.push('--purge')
        return this._call(args)
      },

      // ------------------------------------------------------ 日志
      jobLog: input => {
        const jobId = String(input?.jobId ?? '').trim()
        if (!jobId) throw new Error('需要 jobId')
        const args = ['job-log', '--job-id', jobId]
        if (input?.book) args.push('--book', String(input.book))
        if (input?.since) args.push('--since', String(Number(input.since)))
        return this._call(args)
      },

      logsIndex: input => this._call(['logs-index', ...this._bookArgs(input)]),

      cleanPartials: input => {
        const args = ['clean-partials', ...this._bookArgs(input)]
        if (input?.alsoEmpty) args.push('--also-empty')
        return this._call(args)
      },

      // -------------------------------------------------- 总纲流水线
      outlineState: input => this._call(['outline-state', ...this._bookArgs(input)]),

      // 列出可选的 WorldBook md（供新建书弹窗下拉选择，只读）
      listWorldBooks: () => this._call(['list-world-books']),

      // 模型/降级链配置：读（含 DSH 原生模型目录，无密钥）/ 写（只改各 agent 的 chain）
      modelConfigGet: () => this._call(['model-config-get']),
      modelConfigSet: input => {
        const chains = input?.chains && typeof input.chains === 'object' ? input.chains : {}
        return this._call(['model-config-set', '--data', JSON.stringify(chains)])
      },

      readOutline: input => {
        const kind = typeof input?.kind === 'string' ? input.kind : 'report'
        const args = ['read-outline', ...this._bookArgs(input), '--kind', kind]
        if (kind === 'cand') {
          const cand = String(input?.cand ?? '').toUpperCase()
          if (!['A', 'B', 'C'].includes(cand)) throw new Error('cand 必须是 A/B/C')
          args.push('--cand', cand)
        }
        return this._call(args)
      },
      setStyle: input => {
        const book = typeof input?.book === 'string' ? input.book : ''
        const preset = String(input?.preset ?? '').trim()
        if (!['power-fantasy', 'tragedy', 'suspense'].includes(preset)) {
          throw new Error('preset 必须是 power-fantasy / tragedy / suspense')
        }
        return this._call(['set-style', ...(book ? ['--book', book] : []),
                           '--preset', preset])
      },

      getStyle: input => this._call(['get-style', ...this._bookArgs(input)]),

      initBook: input => {
        const title = String(input?.title ?? '').trim()
        if (!title) throw new Error('书名不能为空')
        const args = ['--title', title]
        if (input.genre) args.push('--genre', String(input.genre))
        if (input.protagonist) args.push('--protagonist', String(input.protagonist))
        if (input.idea) args.push('--idea', String(input.idea))
        if (input.bench) args.push('--bench', String(input.bench))
        // 设定问卷：只有非空才传，没填则完全走老路径
        if (input.settings && typeof input.settings === 'object') {
          const cleaned = {}
          for (const [k, v] of Object.entries(input.settings)) {
            if (v === null || v === undefined) continue
            if (Array.isArray(v)) { if (v.length) cleaned[k] = v }
            else if (String(v).trim()) cleaned[k] = String(v).trim()
          }
          if (Object.keys(cleaned).length) {
            args.push('--settings', JSON.stringify(cleaned))
          }
        }
        // 风格预设（2026-11-10）：建书即定字数/爽点密度/调性，
        // 避免爽文用悲剧的字数与节奏去生成（那会又长又闷）。
        const preset = String(input?.stylePreset ?? '').trim()
        if (['power-fantasy', 'tragedy', 'suspense'].includes(preset)) {
          args.push('--style-preset', preset)
        }
        const label = preset === 'power-fantasy'
          ? `初始化《${title}》（番茄爽文）`
          : `初始化《${title}》`
        return this.jobs.start('init-book', args,
          { label, logDir: this._logDirFor(title) })
      },

      // -------------------------------------------------- 工坊 v2：导演台 / 游戏化
      //
      // 全部同步读（毫秒级）：排片是往 SQLite 插一行，不进 JobRunner。
      // 数据判断都在 state_events.py / novel_api.py，JS 侧只做参数校验与转发。
      gameState: input => {
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        return this._call(['game-state', ...this._bookArgs(input), '--chapter', String(chapter)])
      },

      planAdd: input => {
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        const kind = String(input?.kind ?? '').trim()
        const detail = String(input?.detail ?? '').trim()
        if (!kind || !detail) throw new Error('kind 与 detail 都不能为空')
        const args = ['plan-add', ...this._bookArgs(input), '--chapter', String(chapter),
                      '--kind', kind, '--detail', detail]
        if (input?.entity) args.push('--entity', String(input.entity))
        if (input?.code) args.push('--code', String(input.code))
        if (input?.checkWords) args.push('--check-words', String(input.checkWords))
        return this._call(args)
      },

      planDelete: input => {
        const id = Number(input?.id)
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(id) || id <= 0) throw new Error('id 必须是正整数')
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        return this._call(['plan-delete', ...this._bookArgs(input),
                           '--chapter', String(chapter), '--id', String(id)])
      },

      planSetApplied: input => {
        const id = Number(input?.id)
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(id) || id <= 0) throw new Error('id 必须是正整数')
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        return this._call(['plan-set-applied', ...this._bookArgs(input),
                           '--chapter', String(chapter), '--id', String(id),
                           '--applied', input?.applied === false ? '0' : '1'])
      },

      planReconcile: input => {
        const chapter = Number(input?.chapter)
        if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
        return this._call(['plan-reconcile', ...this._bookArgs(input), '--chapter', String(chapter)])
      },

      planTimeline: input => {
        const entity = String(input?.entity ?? '').trim()
        if (!entity) throw new Error('entity 不能为空')
        return this._call(['plan-timeline', ...this._bookArgs(input), '--entity', entity])
      },

      // ---------------------------------------------------- 任务状态
      jobStatus: input => {
        const id = typeof input?.id === 'string' ? input.id : ''
        const since = Number(input?.since ?? 0)
        const job = this.jobs.status(id, since)
        if (!job) throw new Error(`找不到任务 ${id}`)
        return job
      },

      jobList: () => this.jobs.status(),

      jobCancel: input => {
        const id = typeof input?.id === 'string' ? input.id : ''
        const result = this.jobs.cancel(id)
        if (!result.ok) throw new Error(result.reason)
        return { cancelled: true }
      },
    }
  }

  /** 任务日志落盘目录：<书目录>/.logs/。
   *
   * 2026-11-10：原来只有 _start() 传 logDir，而 outlineNew / outlinePick /
   * worldBible / importWorldBook / createFromWorldBook / initBook 都是直接
   * 调 jobs.start()，没传 → 原始日志从不落盘 → logs-index 永远返回空，
   * 界面「运行日志」除了当前会话什么也看不到。
   */
  _logDirFor(book) {
    return book ? path.join(this.novelRoot, '..', '..', '02_数据', '书库', book, '.logs') : null
  }

  _start(action, input, extraArgs, label) {
    if (this.problems.length) {
      throw new Error(`插件配置有问题：${this.problems.join('；')}`)
    }
    const chapter = Number(input?.chapter)
    if (!Number.isInteger(chapter) || chapter <= 0) throw new Error('chapter 必须是正整数')
    const book = typeof input?.book === 'string' && input.book ? input.book : ''
    const args = [...(book ? ['--book', book] : []), ...extraArgs]
    return this.jobs.start(action, args, { label, logDir: this._logDirFor(book) })
  }
}
