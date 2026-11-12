/**
 * novel-tools.js — 小说工坊给 DSH 会话注册的工具集（Host 半）
 *
 * ## 为什么要有这个文件
 *
 * 旧架构：插件里 subprocess 直调 API，串行跑「细纲→正文→质检→润色」。
 * 问题（见 novel-agent-kit/03-architecture/架构纠偏说明.md）：
 *   - 每轮把前面输出塞进上下文，越滚越长
 *   - 任一环慢就整体阻塞，失败无降级
 *   - 没有长期记忆，每章重投几万字
 *
 * 新架构：**插件不发起任何 LLM 请求**。它只注册工具，会话自己写，
 * 写完调工具存回来。DSH 原生会话自带上下文压缩、长期记忆、多轮连贯。
 *
 * ## 工具清单
 *
 *   novel_snapshot          读本章写作快照（写前必调）
 *   novel_save_chapter      存正文 + 回填伏笔/角色状态
 *   novel_save_foreshadow   单独增改一条伏笔
 *   novel_save_character    单独更新角色状态
 *   novel_save_outline      存世界观/总纲/卷纲/卷弧/细纲
 *   novel_list_books        列出所有书与状态
 *   novel_check             跑质检（风格/世界观/一致性）
 *
 * ## 硬约束
 *
 * - 全部不写全局记忆（工具描述里明确告知模型）
 * - 全部只读写本地文件
 * - 工具内部复用已有 Python 脚本，不重写业务逻辑
 */
import { execFile } from 'node:child_process'
import path from 'node:path'

/** 工具执行超时（读快照/写文件都是本地 IO，60 秒足够） */
const TOOL_TIMEOUT_MS = 60000

/**
 * 把「调用 Python 脚本 + 解析 stdout JSON」封成一个函数。
 * @param {object} deps { pythonPath, toolDir, log }
 */
function makeRunner({ pythonPath, toolDir, log }) {
  return function runPython(script, args = [], { timeout = TOOL_TIMEOUT_MS } = {}) {
    const scriptPath = path.join(toolDir, script)
    return new Promise((resolve, reject) => {
      execFile(
        pythonPath,
        ['-X', 'utf8', scriptPath, ...args],
        { timeout, cwd: toolDir, maxBuffer: 32 * 1024 * 1024, windowsHide: true },
        (error, stdout, stderr) => {
          if (error) {
            const msg = (stderr || stdout || error.message || '').trim()
            log?.(`tool ${script} 失败: ${msg.slice(0, 300)}`)
            return reject(new Error(msg.slice(0, 1500) || `脚本执行失败: ${script}`))
          }
          const text = String(stdout || '').trim()
          if (!text) return resolve({})
          try {
            resolve(JSON.parse(text))
          } catch {
            // 非 JSON 输出（如质检的纯文本报告）原样返回
            resolve({ ok: true, text })
          }
        },
      )
    })
  }
}

/** 统一把工具结果包成 MCP 风格 content 数组 */
function ok(payload) {
  const text = typeof payload === 'string' ? payload : JSON.stringify(payload, null, 1)
  return { content: [{ type: 'text', text }] }
}

/**
 * 注册全部小说工具。
 * @param {any} tools ctx.get('tools') 拿到的服务
 * @param {object} deps { pythonPath, toolDir, log }
 */
export function registerNovelTools(tools, deps) {
  const run = makeRunner(deps)
  const disposers = []

  const add = (def) => {
    try {
      const d = tools.register(def)
      if (typeof d === 'function') disposers.push(d)
    } catch (e) {
      deps.log?.(`注册工具 ${def.name} 失败`, e)
    }
  }

  // ────────────────────────────────────────────────────────────
  // 1. 读快照（最重要的一个工具）
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_snapshot',
    description: [
      '读取某一本书第 N 章的写作快照。**写任何章节之前必须先调用它。**',
      '',
      '返回内容：世界观（硬设定锁死）、本章出场角色卡（含 current_state：',
      '位置/伤势/持有物/已知/尚不知道/在瞒什么）、伏笔台账（含本弧计划埋入',
      '与回收的目标）、本书绑定的风格 Skill 与可调参数、本章节拍卡片、',
      '上一章结尾 800 字（衔接用）。',
      '',
      '为什么必须调：你的会话记忆里没有这本书的设定。凭印象写 = 必然穿帮。',
      '',
      '⚠️ 本工具不写任何全局记忆，只读本地文件。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: {
          type: 'string',
          description: '书名（如「驿路残影」）。不确定时先调 novel_list_books。',
        },
        chapter: {
          type: 'integer',
          description: '章号，从 1 开始。',
          minimum: 1,
        },
        format: {
          type: 'string',
          enum: ['prompt', 'json'],
          description: 'prompt=渲染成可读文本（默认，推荐）；json=原始结构。',
        },
      },
      required: ['book', 'chapter'],
    },
    async execute({ book, chapter, format = 'prompt' }) {
      const args = ['snapshot', '--book', String(book), '--chapter', String(chapter)]
      if (format === 'json') args.push('--json')
      const out = await run('book_snapshot.py', args)
      return ok(out.text || out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 2. 存正文 + 回填
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_save_chapter',
    description: [
      '保存一章正文到书库，并一次性回填本章产生的事实。',
      '',
      '调用时机：正文写完后立刻调，不要拖到最后。',
      '',
      'new_foreshadows / resolved_foreshadows / character_states 这三个字段',
      '就是你章末「产出清单」的结构化版本——把你写的清单拆成 JSON 传进来，',
      '台账和角色状态会自动更新，不用另外调 save_foreshadow / save_character。',
      '',
      '回复用户时不要把整个 JSON 复述一遍，只说「第 N 章已存，新增 X 条伏笔，',
      '回收 Y 条，Z 个角色状态已更新」。',
      '',
      '⚠️ 不写全局记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string', description: '书名' },
        chapter: { type: 'integer', description: '章号', minimum: 1 },
        text: { type: 'string', description: '正文全文（Markdown）' },
        title: { type: 'string', description: '章名（可选，如「暴雨勾魂」）' },
        new_foreshadows: {
          type: 'array',
          description: '本章新增伏笔',
          items: {
            type: 'object',
            properties: {
              content: { type: 'string', description: '伏笔内容（抽象描述，不写具体人名地名）' },
              type: { type: 'string', description: '长线秘辛/人物动机/势力关系/短期悬念/规则类' },
              planned_recover_chapter: { type: 'integer', description: '计划第几章回收' },
              status: { type: 'string', description: '默认「已埋」' },
            },
            required: ['content'],
          },
        },
        resolved_foreshadows: {
          type: 'array',
          description: '本章回收的伏笔',
          items: {
            type: 'object',
            properties: {
              id: { type: 'string', description: '伏笔 ID（如 FS-003）' },
              note: { type: 'string', description: '怎么收的，带出了什么新疑问' },
            },
            required: ['id'],
          },
        },
        character_states: {
          type: 'array',
          description: '本章角色状态变更',
          items: {
            type: 'object',
            properties: {
              character: { type: 'string', description: '角色名' },
              location: { type: 'string', description: '本章结束时在哪' },
              condition: { type: 'string', description: '身体/精神状态' },
              injuries: { type: 'array', items: { type: 'string' }, description: '伤势' },
              possessions: { type: 'array', items: { type: 'string' }, description: '持有的关键物品' },
              knows: { type: 'array', items: { type: 'string' }, description: '本章新知道了什么' },
              unknown: { type: 'array', items: { type: 'string' }, description: '仍不知道的关键信息' },
              hiding: { type: 'array', items: { type: 'string' }, description: '在瞒什么' },
            },
            required: ['character'],
          },
        },
        items: {
          type: 'array',
          description: [
            '本章出现/变动的装备、物品、宠物。只登记「有剧情意义」的，',
            '不要登记一杯水、一支笔这种。',
            '',
            '登记后代码会自动校验并回报问题：',
            '  · 太笼统的名字会被拒收（提示你用能区分的名字）',
            '  · 已经离开角色的东西（已毁/已给）会被标出来',
            '  · 正文里出现但没登记的东西会作为「候选」提示给你',
            '  · 长期未出现的物品会提醒你是否该标记遗失',
            '',
            '工具返回里看 items_created / item_warnings / item_candidates 三个字段。',
          ].join('\n'),
          items: {
            type: 'object',
            properties: {
              name: { type: 'string', description: '物品名（能区分的写法，如「褪色的红绳」）' },
              aliases: { type: 'array', items: { type: 'string' }, description: '别名（正文里的其他叫法）' },
              kind: {
                type: 'string',
                enum: ['装备', '消耗品', '宠物', '关键道具', '货币', '其它'],
                description: '类别',
              },
              owner: { type: 'string', description: '当前持有者（角色名，空=无主）' },
              effects: { type: 'string', description: '作用/机制' },
              status: {
                type: 'string',
                enum: ['active', 'lost', 'destroyed', 'consumed', 'given_away'],
                description: '状态，默认 active',
              },
              state: { type: 'object', description: '附加状态，如 {worn:true, durability:80}' },
              notes: { type: 'string', description: '备注' },
            },
            required: ['name'],
          },
        },
      },
      required: ['book', 'chapter', 'text'],
    },
    async execute(input) {
      const payload = JSON.stringify(input)
      const out = await run('novel_tools_api.py', ['save-chapter', '--data', payload])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 3. 单独存伏笔
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_save_foreshadow',
    description: [
      '新增或更新一条伏笔（不写正文时用）。',
      '',
      '什么时候用：用户在聊天里说「这里埋一个伏笔」，或你只想补台账不改正文。',
      '正常情况下写完整章用 novel_save_chapter 一次回填即可。',
      '',
      'task 留空会自动分配 FS-xxx 编号。',
      '⚠️ 不写全局记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string' },
        id: { type: 'string', description: '伏笔 ID，留空则自动编号' },
        content: { type: 'string', description: '伏笔内容（抽象描述）' },
        type: { type: 'string', description: '长线秘辛/人物动机/势力关系/短期悬念/规则类' },
        status: { type: 'string', description: '待埋/已埋/触发中/已回收/过期' },
        planted_chapter: { type: 'integer', description: '哪章埋的' },
        planned_recover_chapter: { type: 'integer', description: '计划哪章回收' },
      },
      required: ['book', 'content'],
    },
    async execute(input) {
      const out = await run('novel_tools_api.py',
        ['save-foreshadow', '--data', JSON.stringify(input)])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 4. 单独存角色状态
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_save_character',
    description: [
      '更新一个角色的当前状态（位置/伤势/持有物/已知/尚不知道/在瞒什么）。',
      '',
      '什么时候用：写章过程中角色状态变了，但正文还没写完；或者用户手动纠正。',
      'normal 情况下写完整章用 novel_save_chapter 一次回填。',
      '',
      '⚠️ 不写全局记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string' },
        character: { type: 'string', description: '角色名' },
        chapter: { type: 'integer', description: '第几章的状态' },
        location: { type: 'string' },
        condition: { type: 'string' },
        injuries: { type: 'array', items: { type: 'string' } },
        possessions: { type: 'array', items: { type: 'string' } },
        knows: { type: 'array', items: { type: 'string' } },
        unknown: { type: 'array', items: { type: 'string' } },
        hiding: { type: 'array', items: { type: 'string' } },
      },
      required: ['book', 'character'],
    },
    async execute(input) {
      const out = await run('novel_tools_api.py',
        ['save-character', '--data', JSON.stringify(input)])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 5. 存大纲类资产
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_save_outline',
    description: [
      '保存大纲类资产到书库。kind 决定存到哪个文件：',
      '',
      '- worldbook  世界观母本（WorldBook.md）——通常是调研会话产出',
      '- outline    总纲（总纲.md）',
      '- volume     卷纲（卷纲_第N卷.md），需带 volume 参数',
      '- arc        卷弧（卷弧_第N卷.md），需带 volume 参数',
      '- chapter_beat 单章节拍卡（细纲_第N章.md），需带 chapter 参数',
      '',
      '内容会覆盖同名文件（旧版自动备份为 .bak）。',
      '⚠️ 不写全局记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string' },
        kind: {
          type: 'string',
          enum: ['worldbook', 'outline', 'volume', 'arc', 'chapter_beat'],
        },
        content: { type: 'string', description: 'Markdown 全文' },
        volume: { type: 'integer', description: 'kind=volume/arc 时必填' },
        chapter: { type: 'integer', description: 'kind=chapter_beat 时必填' },
      },
      required: ['book', 'kind', 'content'],
    },
    async execute(input) {
      const out = await run('novel_tools_api.py',
        ['save-outline', '--data', JSON.stringify(input)])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 6. 列书
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_list_books',
    description: [
      '列出所有书的书名、题材、进度、章节数。',
      '',
      '什么时候用：用户说「继续写」「写下一章」但没说是哪本书时，先调这个确认；',
      '或者你调 novel_snapshot 报「找不到书」时。',
      '⚠️ 只读，不写记忆。',
    ].join('\n'),
    parameters: { type: 'object', properties: {} },
    async execute() {
      const out = await run('book_snapshot.py', ['books'])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 7. 质检
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_check',
    description: [
      '对一章正文跑确定性检查（不调模型，纯代码规则）：',
      '',
      '- style  文风：意象密度、直白心理占比、上帝视角、句长分布、人物微动作缺失、AI 腔',
      '- world  世界观：禁词、力量层级旁白、认知动词超量、标点、节奏、感官覆盖',
      '- dup    跨章重复：与上 3 章整句复用 / 结尾套式 / n-gram 复用率',
      '- all    全部跑（默认）',
      '',
      '返回问题清单（P0 必须改 / P1 建议改）。',
      '这是**机械检查**，不能替代你自己的审阅——语义问题（人设崩、逻辑漏洞、',
      '情绪不到位）它查不出来，那要靠你和质检会话。',
      '',
      '⚠️ dup 只查字面重合：把上章骨架换一套措辞重写，它抓不到，那种要靠质检读。',
      '⚠️ 只读，不写记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string' },
        chapter: { type: 'integer' },
        kind: { type: 'string', enum: ['style', 'world', 'dup', 'all'] },
        text: {
          type: 'string',
          description: '要检查的正文；不传则读书库里该章的文件',
        },
      },
      required: ['book', 'chapter'],
    },
    async execute(input) {
      const out = await run('novel_tools_api.py',
        ['check', '--data', JSON.stringify({ kind: 'all', ...input })])
      return ok(out)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 8. 记忆自检（记忆隔离防线 3）
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_memory_audit',
    description: [
      '扫描 DSH 跨会话记忆库，找出「误存了本书剧情」的条目。',
      '',
      '为什么需要：DSH 记忆的粒度是工作区，同工作区的三个会话共享记忆。',
      '如果某次把角色名、伏笔、世界观存进了记忆，下次别的会话会误以为那是',
      '既定设定 —— 这叫串味。本工具负责事后巡检把漏网的挑出来。',
      '',
      '判定：命中书库里的真实书名，或命中多个剧情特征词，且不含工程类词。',
      '（「九曲回肠」是成语不会被误报；「用户不喜欢糖纸式重复」是通用偏好也不会。）',
      '',
      '只在你或用户怀疑记忆串味时调，不要每轮都调。',
      '⚠️ 本工具默认只读；带 fix=true 才会删条目（删前请先给用户看清单）。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        all: {
          type: 'boolean',
          description: '扫全部工作区的记忆（默认只扫当前工作区）。',
        },
        fix: {
          type: 'boolean',
          description: '删除可疑条目。默认 false（只报告）。删前务必先给用户看清单。',
        },
      },
      required: [],
    },
    async execute({ all = false, fix = false } = {}) {
      const args = ['--audit']
      if (all) args.push('--all')
      if (fix) args.push('--fix')
      const out2 = await run('memory_audit.py', args)
      return ok(out2)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 9. 跨章检索（2026-11-11 新增）
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_search',
    description: [
      '在本书里跨章检索。**查前文怎么写的时候必须用它**，不要凭记忆。',
      '',
      '三种 action：',
      '- `search`（默认）在正文/大纲/角色卡里搜关键词，返回命中段落 + 章号',
      '- `mentions` 查某个角色/物品出现在哪几章（做一致性对比）',
      '- `timeline` 按章列出时间锚点（查「第10章说三天后，第11章又回到当天」这类错乱）',
      '',
      '什么时候用：',
      '- 写第 40 章前想知道「第 3 章怎么描写父亲的死」→ search',
      '- 质检时想确认「他第 3 章怕水，这章下水了没」→ mentions',
      '- 卷纲要接前文，确认没有矛盾 → search + timeline',
      '',
      '⚠️ 纯关键词匹配，不是语义检索。没搜到就换关键词再试。',
      '⚠️ 只读，不写记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string', description: '书名' },
        action: {
          type: 'string',
          enum: ['search', 'mentions', 'timeline'],
          description: 'search=关键词搜（默认）/ mentions=某名字出现位置 / timeline=时间线',
        },
        query: { type: 'string', description: 'action=search 时的关键词' },
        name: { type: 'string', description: 'action=mentions 时的角色名或物品名' },
        scope: {
          type: 'string',
          enum: ['chapters', 'outline', 'all', 'meta'],
          description: 'search 的搜索范围：chapters 只搜正文 / outline 只搜大纲 / all 都搜（默认）/ meta 只搜角色卡伏笔物品',
        },
      },
      required: ['book'],
    },
    async execute({ book, action = 'search', query, name, scope = 'all' }) {
      const out2 = await run('novel_tools_api.py', [
        'search', '--data',
        JSON.stringify({ book, action, query, name, scope }),
      ])
      return ok(out2)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 10. 全书体检 + 发布元数据（2026-11-11 新增）
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_audit',
    description: [
      '两个 action，解决「单章检查查不到」和「发布素材没处来」两个缺口。',
      '',
      '**action="audit"（默认）：跨章体检**',
      '不查句子（那是 novel_check 的事），查结构：',
      '- 章节断裂（第5章有、第6章缺、第7章有）',
      '- 伏笔过期（计划第8章回收，写到30章还没收）→ 超10章报 P0',
      '- 死伏笔堆积（未回收超 10 条）',
      '- 物品幽灵（最近3章用了台账里没有的东西）',
      '- 时间线锚点汇总（供人工确认有无倒退）',
      '- 角色悬念过载（「尚不知道」超 6 条，读者记不住）',
      '',
      '**action="publish"：发布素材提取**',
      '- 章节标题候选（从正文动作/物件提取）',
      '- 简介原料（首段 + 冲突句）',
      '- 字数与是否达标',
      '',
      '⚠️ 标题/简介是**原料**不是成品。好标题要理解剧情，',
      '   必须由打磨会话重写，不要直接抽句子用。',
      '⚠️ 只读，不写记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string', description: '书名' },
        action: {
          type: 'string',
          enum: ['audit', 'publish'],
          description: 'audit=跨章体检（默认）/ publish=发布素材',
        },
        chapter: { type: 'integer', description: 'action=publish 时必填' },
      },
      required: ['book'],
    },
    async execute({ book, action = 'audit', chapter = 0 }) {
      const payload = { book, action, chapter }
      const out2 = await run('novel_tools_api.py', [
        'audit', '--data', JSON.stringify(payload),
      ])
      return ok(out2)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 10. 物品台账（2026-11-11 补注册）
  //     之前只有 Python 侧 cmd_items，没注册成会话可调的工具，
  //     导致质检会话照文档去调 novel_items 会调不到（三个会话都报了这点）。
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_items',
    description: [
      '物品/装备/宠物台账，只读查询与一致性检查。',
      '',
      '三种 action：',
      '- `list`（默认）列出物品，可按 owner/kind/status 过滤',
      '- `audit` 台账侧跨章检查：长期未出现的物品（>20章）、归属矛盾',
      '- `check-text` 从正文里找「拿出X/掏出X/「X」」候选，',
      '   看有哪些东西出现了但台账没登记（启发式，有噪声）',
      '',
      '什么时候用：',
      '- 质检时确认「这章用的东西台账里有吗」→ check-text',
      '- 质检时确认「这个东西是不是丢了忘了标」→ audit',
      '- 打磨时看角色手上到底有什么 → list',
      '',
      '⚠️ 只读。登记走 novel_save_chapter 的 items 参数。',
      '⚠️ 不写记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string', description: '书名' },
        action: {
          type: 'string',
          enum: ['list', 'audit', 'check-text'],
          description: 'list=列出（默认）/ audit=跨章检查 / check-text=从正文找候选',
        },
        owner: { type: 'string', description: 'action=list 时按持有者过滤' },
        kind: {
          type: 'string',
          enum: ['装备', '消耗品', '宠物', '关键道具', '货币', '其它'],
          description: 'action=list 时按类别过滤',
        },
        status: {
          type: 'string',
          enum: ['active', 'lost', 'destroyed', 'consumed', 'given_away'],
          description: 'action=list 时按状态过滤',
        },
        chapter: { type: 'integer', description: 'action=audit/check-text 时的章号' },
        text: { type: 'string', description: 'action=check-text 时传正文；不传则读该章文件' },
      },
      required: ['book'],
    },
    async execute({ book, action = 'list', owner, kind, status, chapter = 0, text }) {
      const payload = { book, action, owner, kind, status, chapter, text }
      const out2 = await run('novel_tools_api.py', [
        'items', '--data', JSON.stringify(payload),
      ])
      return ok(out2)
    },
  })

  // ────────────────────────────────────────────────────────────
  // 12. 篇幅规划（2026-11-11 新增）
  //     之前「几卷、每卷几章、总字数」只存在于调研会话写的 markdown 立项表里，
  //     代码完全不知道 → 卷号反推的第 3 级判定永远走不通，
  //     novel_audit 也无法检查「计划 3 卷实际写了 5 卷」。
  // ────────────────────────────────────────────────────────────
  add({
    name: 'novel_book_meta',
    description: [
      '把篇幅规划写进 book.json，并做一致性校验。**调研会话在立项阶段必须调一次。**',
      '',
      '为什么需要：不写进去，系统就不知道这本书有几卷、每卷几章。后果：',
      '  · 卷号反推失效（卷弧没写章段时算不出本章属第几卷）',
      '  · novel_audit 查不出「计划 3 卷实际写了 5 卷」这类偏离',
      '  · 总字数算错（如 3卷×70章×3000字=63万 却写 120万）系统不会提醒',
      '',
      '**它自带算数校验**：调了会自动算「卷数 × 每卷章数 × 单章字数」',
      '与 target_words 对不对得上，对不上就进 warnings。',
      '',
      '只传要改的字段，不传的保持不变。',
      '⚠️ 不写记忆。',
    ].join('\n'),
    parameters: {
      type: 'object',
      properties: {
        book: { type: 'string', description: '书名' },
        volume_count: { type: 'integer', description: '总共几卷' },
        chapters_per_volume: { type: 'integer', description: '每卷多少章（用于反推卷号）' },
        target_words: { type: 'integer', description: '目标总字数（会与计算值校验）' },
        word_min: { type: 'integer', description: '单章最少字数（novel_check 会校验）' },
        word_max: { type: 'integer', description: '单章最多字数' },
        payoff_per_chapter: { type: 'integer', description: '每章最少爽点数' },
        genre: { type: 'string', description: '题材' },
        protagonist: { type: 'string', description: '主角名' },
        one_line_idea: { type: 'string', description: '一句话钩子' },
        platform: { type: 'string', description: '发布平台（番茄/起点…）' },
      },
      required: ['book'],
    },
    async execute(input) {
      const out2 = await run('novel_tools_api.py', [
        'book-meta', '--data', JSON.stringify(input),
      ])
      return ok(out2)
    },
  })

  deps.log?.(`已注册 ${disposers.length || 12} 个小说工具`)

  // 返回一个统一 dispose，供 ctx.effect 清理
  return () => {
    for (const d of disposers) {
      try { d() } catch { /* 忽略 */ }
    }
  }
}
