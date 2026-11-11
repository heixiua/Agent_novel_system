// 工坊 v2 渲染自检：真正把 main 组件渲染一遍（用最小 React 桩递归展开），
// 验证游戏模式能出界面、切到流水线也不炸、DOM 里含关键区块文本。
// check-contract.mjs 只验证 factory/注册，不渲染组件 —— 这个补上那一层。
import fs from 'node:fs'
import vm from 'node:vm'

const src = fs.readFileSync('./client.js', 'utf8')

// 最小 React：createElement 返回可递归的 vnode；useState 按「组件实例」隔离状态。
// 关键：每个自定义组件调用前设置 currentOwner，state 用 owner+序号做 key，
// 避免多个组件的 slot 0 互相覆盖（否则 form 会被别的组件的 useState 顶成 null）。
const stateSlots = new Map()
let slotCursor = 0
let currentOwner = 'root'
// ★ 模拟 React 的 Rules of Hooks：记录每个组件每次渲染用掉的 hook 数。
// 若同一组件两次渲染 hook 数不同（典型：条件 return 提前截断了后面的 hook），
// 真实 React 会抛 "Rendered more hooks than during the previous render" → 白屏。
// 之前这层没做，导致「点创作流水线白屏」的 bug 没被自检抓到。
const hookCounts = new Map()   // owner -> 上一次渲染的 hook 数
let hookViolations = []
function resetCursor(owner) {
  // 每次进入组件时先结算上一次：但数量在组件 return 时才定，故用 endComponent()
  slotCursor = 0
  currentOwner = owner || 'root'
}
function endComponent(owner) {
  // 只对 NovelPanel（owner='root'）做跨渲染比较：它是唯一带条件 return 的组件，
  // 也正是「点创作流水线白屏」的出错点。子组件按名字去重会产生误报
  // （同一类型的多个实例各自有 hook 状态），所以不纳入。
  if (owner !== 'root') return
  if (hookCounts.has(owner) && hookCounts.get(owner) !== slotCursor) {
    hookViolations.push(`${owner}: 上次 ${hookCounts.get(owner)} 个 hook，本次 ${slotCursor} 个（Rules of Hooks 违规 → 真实 React 会白屏）`)
  }
  hookCounts.set(owner, slotCursor)
}
function countHook() { return slotCursor++ }
const React = {
  // 真实 React 把 children 也塞进 props.children；自定义组件（Section/NvPanel 等）
  // 都是从 props.children 读的。以前只放 vnode.children，导致这类组件的子内容
  // 在自检里被静默吞掉（空库引导明明写了却测不到）。两处都放，行为才接近真实。
  createElement: (type, props, ...children) => {
    const flat = children.flat(3)
    const p = Object.assign({}, props || {})
    if (flat.length && p.children === undefined) p.children = flat.length === 1 ? flat[0] : flat
    return { type, props: p, children: flat }
  },
  useState(initial) {
    const i = countHook()
    const key = currentOwner + '#' + i
    if (!stateSlots.has(key)) stateSlots.set(key, typeof initial === 'function' ? initial() : initial)
    const set = v => { const cur = stateSlots.get(key); stateSlots.set(key, typeof v === 'function' ? v(cur) : v) }
    return [stateSlots.get(key), set]
  },
  useEffect: () => { countHook() },
  useMemo: fn => { countHook(); return fn() },
  useCallback: fn => { countHook(); return fn },
  useRef: v => { countHook(); return { current: v } },
  useSyncExternalStore: (_sub, get) => { countHook(); return get() },
}

// 可控 localStorage：默认空（→ 游戏模式）；模式记忆场景里塞 'pipeline'
const fakeStorage = { _v: null,
  getItem(k) { return this._v }, setItem(k, v) { this._v = v } }
const sandbox = {
  window: { __ModuleLoader__: { load() {} }, localStorage: fakeStorage },
  navigator: { language: 'zh-CN' },
  document: { head: { appendChild() {} }, getElementById: () => null,
    createElement: () => ({ set textContent(v) {}, set id(v) {}, dataset: {} }) },
  console, setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  clearInterval: () => {}, fetch: async () => ({ text: async () => '{"ok":true,"data":{}}' }),
  AbortController: class { constructor() { this.signal = null } abort() {} },
  URL, JSON, Date, Math, Number, String, Object, Array, Promise, Error, Map, Set, RegExp,
}
sandbox.globalThis = sandbox
sandbox.self = sandbox.window
const context = vm.createContext(sandbox)
vm.runInContext(src, context, { filename: 'client.js' })

// 重新取 factory：上面的 load 是空的，改用源码里暴露的全局？不 —— 复刻 load 捕获
let loadedFactory = null
sandbox.window.__ModuleLoader__.load = entry => { loadedFactory = entry.factory }
vm.runInContext(src, context, { filename: 'client.js' })
const mod = loadedFactory(req => { if (req === 'react') return React; throw new Error('bad require ' + req) })

let panelComponent = null
const ctx = {
  slots: {
    inject(_name, fn) { fn() },
    register(options, component) {
      if (options.name === 'main' && options.key === 'novel-studio') panelComponent = component
    },
  },
}
mod.apply(ctx)
if (typeof panelComponent !== 'function') { console.log('!! 没抓到 main 组件'); process.exit(1) }

// 递归展开 vnode → 收集所有文本 + className
function walk(vnode, texts, classes, depth = 0) {
  if (depth > 60 || vnode == null || vnode === false || vnode === true) return
  if (Array.isArray(vnode)) { for (const c of vnode) walk(c, texts, classes, depth + 1); return }
  if (typeof vnode === 'string' || typeof vnode === 'number') { texts.push(String(vnode)); return }
  if (typeof vnode !== 'object') return
  if (vnode.props && typeof vnode.props === 'object') {
    if (vnode.props.className) classes.push(String(vnode.props.className))
  }
  // 自定义组件：调用它拿 vnode 再展开
  if (typeof vnode.type === 'function') {
    const savedOwner = currentOwner, savedCursor = slotCursor
    const owner = vnode.type === panelComponent ? 'root' : (vnode.type.name || 'anon')
    resetCursor(owner)
    let out
    try { out = vnode.type(vnode.props || {}) } catch (e) {
      texts.push('__THROW__[' + (vnode.type.name || '?') + ']:' + e.message.replace(/\s+/g, '_'))
      if (e.stack) texts.push('__STACK__:' + e.stack.split('\n').slice(0, 3).join(' | ').replace(/\s+/g, '_'))
      currentOwner = savedOwner; slotCursor = savedCursor
      return
    }
    // 组件函数已返回 → 结算它这次用掉的 hook 数（含条件 return 后的差异）
    if (vnode.type === panelComponent) endComponent('root')
    walk(out, texts, classes, depth + 1)
    currentOwner = savedOwner; slotCursor = savedCursor
    return
  }
  // 原生元素：优先级 props.children（真实 React）→ vnode.children（桩），只递归一次
  const kids = (vnode.props && vnode.props.children !== undefined)
    ? vnode.props.children : vnode.children
  walk(kids, texts, classes, depth + 1)
}

// 默认种子：让 GamePanel 直接渲染三栏主体（而不是 loading 占位），
// ChapterReader 有正文，NvPanel 默认折叠。否则自检只测到加载态，结构断言失真。
const DEFAULT_SEED = {
  'GamePanel#0': {},       // game（非 null）
  'GamePanel#1': null,     // err
  'GamePanel#2': false,    // loading（★ 关键：false 才渲染三栏 body）
  'GamePanel#3': null,     // selected
  'GamePanel#4': null,     // entityDetail
  'GamePanel#5': [],       // timeline
  'GamePanel#6': false,    // guideOpen
  'GamePanel#7': 7,        // readingChapter
  'ChapterReader#0': { ok:true, chineseChars:4294,
    text:'# 第7章 小桃的直觉\n\n后厨排风扇在头顶低鸣。\n\n小桃推门进来，说闻得到他身上的味道越来越淡了。' },
  'ChapterReader#1': false,
  'ChapterReader#2': null,
}
function renderPanel(seed) {
  stateSlots.clear()
  for (const [k, v] of Object.entries(DEFAULT_SEED)) stateSlots.set(k, v)
  if (seed) for (const [k, v] of Object.entries(seed)) stateSlots.set(k, v)
  hookViolations = []
  resetCursor('root')
  const vnode = panelComponent({})
  // NovelPanel 是直接调用（不在 walk 里），这里手动结算
  endComponent('root')
  const texts = [], classes = []
  walk(vnode, texts, classes)
  return { text: texts.join(' '), classes,
           hookCount: hookCounts.get('root'),
           hookViolations: [...hookViolations] }
}

// ★ 关键回归：先验证「旧代码」会被这条规则抓到 —— 直接检查 hookCounts 逻辑生效
// 默认游戏模式
const r1 = renderPanel()
const joined = r1.text
const throws = joined.match(/__THROW__\[[^\]]+\]:[^\s]+|__THROW__:[^\s]+/g) || []
console.log('=== 渲染一次（默认 = 三栏工作台）===')
console.log('文本长度:', joined.length, '| class 数:', r1.classes.length)
console.log('异常:', throws.length ? throws.join(' ; ') : '无')
// v3 结构断言：三栏栅格 + 中栏阅读器 + 右栏折叠面板 + 主题根
const v3 = {
  '三栏 nv-cols': r1.classes.some(c => c.includes('nv-cols')),
  '中栏 nv-main': r1.classes.some(c => c.includes('nv-main')),
  '阅读器 nv-reader': r1.classes.some(c => c.includes('nv-reader')),
  '右栏 nv-side': r1.classes.some(c => c.includes('nv-side')),
  '折叠面板 nv-panel': r1.classes.some(c => c.includes('nv-panel')),
  '主题根 nv-root': r1.classes.some(c => c.includes('nv-root')),
  // 2026-11-11：路径C占位与导演台面板已按用户要求删除，
  // 断言改为「已删」而不是「存在」。
  '路径C已删': !joined.includes('对话式改设定'),
  // 导演台/路径C 面板已从侧栏删除。渲染文本里可能仍出现「导演台」
  // （i18n 字典里有 game.desk.title），所以改断言源码里没有面板定义，
  // 而不是断言渲染文本不含该词。
  '导演台面板已删': !src.includes("id: 'desk'"),
  '路径C面板已删': !src.includes("id: 'pathc'"),
}
console.log('v3 结构:', Object.entries(v3).map(([k, v]) => `${k}=${v}`).join(' '))
console.log('关键文本命中:',
  ['队伍', '任务日志', '小说工坊'].map(k => `${k}=${joined.includes(k)}`).join(' '))
if (throws.length) { console.log('!! 渲染抛错'); process.exit(1) }
if (Object.values(v3).some(v => !v)) { console.log('!! v3 三栏结构不全'); process.exit(1) }

// 流水线模式：NovelPanel 由 renderPanel 直接调用（owner=root），
// gameMode 是它的第 0 个 useState → key = root#0，置 false 即切到流水线。
const r2 = renderPanel({ 'root#0': false })
const throws2 = r2.text.match(/__THROW__\[[^\]]+\]:[^\s]+/g) || []
console.log('\n=== 渲染一次（切到创作流水线）===')
console.log('文本长度:', r2.text.length, '| 异常:', throws2.length ? throws2.join(' ; ') : '无')
// 首次渲染 status=null（useEffect 在桩里不跑），显示 loading 占位而非 ns-grid —— 预期。
// 流水线模式判定：不再是游戏三栏，且顶部出现「◈ 游戏模式」切回按钮（game 文案）。
const noGameCols = !r2.classes.some(c => c.includes('nv-cols'))
// 流水线模式判定：不再是游戏三栏，且顶部出现切回「阅读模式」的按钮。
// 2026-11-11 文案改定位后，游戏模式按钮显示为「阅读模式」，所以按这个找。
const hasSwitchBack = r2.text.includes('阅读模式') || r2.text.includes('游戏模式')
console.log('无游戏三栏:', noGameCols, '| 有切回按钮:', hasSwitchBack)
if (throws2.length) { console.log('!! 流水线模式渲染抛错'); process.exit(1) }
if (!noGameCols || !hasSwitchBack) { console.log('!! 切到流水线后布局不对'); process.exit(1) }

// ★ 白屏回归断言：两次渲染 NovelPanel 用掉的 hook 数必须一致。
// 旧版把 useMemo 放在 `if(gameMode) return` 后面，两次数量不同 → 真实 React 白屏。
console.log('\n=== Rules of Hooks 回归 ===')
console.log('游戏模式 hook 数:', r1.hookCount, '| 流水线模式 hook 数:', r2.hookCount)
console.log('hook 违规:', r2.hookViolations.length ? r2.hookViolations.join(' ; ') : '无')
if (r2.hookViolations.length) {
  console.log('!! 两次渲染 hook 数不一致 —— 切模式会白屏')
  process.exit(1)
}

// 空书库（删光书后）：v3 起仍显示三栏工作台（不再回退旧流水线），
// 中栏显示「书库为空」引导、左栏有「新建书」，且绝不抛错。
// 曾经的 `!noBooks` 守卫会把空库挡回旧布局，用户误以为重构没生效 —— 已移除。
// slot: #0 gameMode, #1 books, #6 loading —— 别数错（useUi 还占一个）
const r3 = renderPanel({
  'root#0': true, 'root#1': { books: [], active: null }, 'root#6': false,
})
const throws3 = r3.text.match(/__THROW__\[[^\]]+\]:[^\s]+/g) || []
console.log('\n=== 空书库（删光书后）===')
console.log('异常:', throws3.length ? throws3.join(' ; ') : '无',
            '| 三栏 nv-cols:', r3.classes.some(c => c.includes('nv-cols')),
            '| 含「书库为空」:', r3.text.includes('书库为空'),
            '| 含「新建书」:', r3.text.includes('新建书'))
if (throws3.length) { console.log('!! 空书库渲染抛错'); process.exit(1) }
if (!r3.classes.some(c => c.includes('nv-cols'))) {
  console.log('!! 空书库没显示 v3 三栏工作台（旧 noBooks 守卫可能又回来了）'); process.exit(1)
}
if (!r3.text.includes('书库为空') || !r3.text.includes('新建书')) {
  console.log('!! 空书库缺少「书库为空」引导或「新建书」入口'); process.exit(1)
}
if (r3.hookViolations.length) {
  console.log('!! 空书库 hook 数不一致:', r3.hookViolations.join(' ; ')); process.exit(1)
}

// ── 流水线模式 + 空书库：必须给出明确的下一步 ──
// 2026-11-10 用户指出：默认空库走游戏模式没问题是好的，但切到创作流水线后
// 旧分支只显示一句「书库为空」、无任何下一步，世界观栏也根本不渲染。
// 2026-11-11 架构纠偏后又改了一次：原来的「三步卡片」里第 2、3 步
// （世界观自动就位 / 生成总纲）现在都不在插件里做了，留着会误导，
// 所以精简成「一句话 + 新建书按钮 + 一句真话」。断言改为检查这三样。
const r3b = renderPanel({
  'root#0': false, 'root#1': { books: [], active: null }, 'root#6': false,
})
const throws3b = r3b.text.match(/__THROW__\[[^\]]+\]:[^\s]+/g) || []
const hasStart = r3b.text.includes('从这里开始')
const hasNewBookBtn = r3b.text.includes('新建书')
// 必须说清楚「插件只展示，正文由会话产出」，否则用户以为点按钮能生成
const hasHonestNote = r3b.text.includes('会话')
const hasNoStaleSteps = !r3b.text.includes('世界观自动就位')
console.log('\n=== 流水线模式·空书库引导 ===')
console.log('异常:', throws3b.length ? throws3b.join(' ; ') : '无',
            '| 含「从这里开始」:', hasStart,
            '| 有新建书按钮:', hasNewBookBtn,
            '| 说明由会话产出:', hasHonestNote,
            '| 已删过时步骤:', hasNoStaleSteps)
if (throws3b.length) { console.log('!! 流水线空库渲染抛错'); process.exit(1) }
if (!hasStart || !hasNewBookBtn || !hasHonestNote || !hasNoStaleSteps) {
  console.log('!! 流水线空库引导不完整（缺按钮或说明，或仍留过时步骤）')
  process.exit(1)
}
if (r3b.hookViolations.length) { console.log('!! 流水线空库 hook 数不一致'); process.exit(1) }

// ── CSS 层审计：双主题 + 无硬编码色值（组件规则里）──
console.log('\n=== 双主题 / 语义 token 审计 ===')
const cssAudit = (() => {
  // 从 client.js 里抠出 const CSS = `...` 块。文件可能是 CRLF，统一按 \n 处理。
  const norm = src.replace(/\r\n/g, '\n')
  const ci = norm.indexOf('const CSS = `')
  const ce = norm.indexOf('\n`\n\n    // ---------------------------------------------------------------- store', ci)
  const css = ce > ci ? norm.slice(ci + 'const CSS = `'.length, ce) : ''
  const hasDark = css.includes('body[data-ds-dark-theme] .nv-root')
  // 阅读三件套都用正则匹配任意数值：字号/行高/行宽都会随版式调
  // （17→18px、1.9→1.95、720→780→980）。断言只要求「token 存在且数值合法」，
  // 不锁死具体数字，否则每次调版式都要改自检。
  const hasTokens = /--nv-reading-size:\s*\d+px/.test(css) &&
                    /--nv-reading-leading:\s*[\d.]+/.test(css) &&
                    // 阅读宽度用正则匹配任意值：它会随版式调整（720 → 780），
  // 断言只要求「这个 token 存在且是 px」，不锁死具体数字，
  // 否则每次调版式都要改自检。
  /--nv-reading-width:\s*\d+px/.test(css)
  // 组件规则（token 定义块之后）里的 #hex / rgb() 应只在 :where 之类不存在；
  // 取第一个 `}` 之后（token 块结束）到末尾，找字面色
  const afterTokens = css.slice(css.indexOf('color-scheme: dark;'))
  const literals = (afterTokens.match(/#[0-9a-fA-F]{3,8}\b|rgba?\(/g) || [])
  return { hasDark, hasTokens, literals: literals.length, cssLen: css.length }
})()
console.log('  深色覆盖:', cssAudit.hasDark, '| 阅读 token(17/1.9/720):', cssAudit.hasTokens,
            '| 组件区字面色:', cssAudit.literals, '| CSS 长度:', cssAudit.cssLen)
if (!cssAudit.hasDark || !cssAudit.hasTokens) { console.log('!! 双主题或阅读 token 缺失'); process.exit(1) }
if (cssAudit.literals > 0) { console.log('!! 组件规则里出现字面色值（违反语义 token 约束）'); process.exit(1) }

// ── 模式记忆回归（2026-11-09）：离开时在流水线，再进来应仍是流水线 ──
// 不预置 root#0，让 useState(readMode) 真正读 localStorage。
console.log('\n=== 模式记忆（上次离开=创作流水线）===')
fakeStorage._v = 'pipeline'
const r4 = renderPanel({ 'root#1': { books: [{ name: 'X', active: true }], active: 'X' }, 'root#6': false })
const throws4 = r4.text.match(/__THROW__\[[^\]]+\]:[^\s]+/g) || []
const stayedPipeline = !r4.classes.some(c => c.includes('nv-cols')) && r4.text.includes('游戏模式')
console.log('  异常:', throws4.length ? throws4.join(' ; ') : '无',
            '| 仍是流水线(无 nv-cols):', stayedPipeline)
if (throws4.length) { console.log('!! 模式记忆场景渲染抛错'); process.exit(1) }
if (!stayedPipeline) { console.log('!! 模式没记住：存了 pipeline 却仍进游戏模式'); process.exit(1) }
if (r4.hookViolations.length) { console.log('!! 模式记忆 hook 数不一致'); process.exit(1) }
fakeStorage._v = null   // 复位，不影响后续

// ── 单本书可删回归（2026-11-09）：别再出现「书库只有一本→删除按钮 disabled→点了没反应」──
console.log('\n=== 单本书删除可用性审计 ===')
const normSrc = src.replace(/\r\n/g, '\n')
const singleBookBlock = normSrc.includes('disabled: busy || (books ?? []).length <= 1')
const miniDisabledCss = normSrc.includes('.ns-mini:disabled')
console.log('  旧「单本书禁用删除」残留:', singleBookBlock, '| .ns-mini:disabled 可见样式:', miniDisabledCss)
if (singleBookBlock) { console.log('!! 单本书删除又被禁用了'); process.exit(1) }
if (!miniDisabledCss) { console.log('!! 禁用态样式缺失（用户会以为按钮能点）'); process.exit(1) }

// ── 世界观栏（方案 A 上游）源码级断言 ──
//
// 2026-11-11 架构纠偏：importWorldBook / worldBible / createFromWorldBook
// 走旧 outline_pipeline（串行 agent + 直调 API），已从后端移除。
// 这些入口现在改成「引导用户去会话里做」，所以断言改成：
//   1. 前端**不再调用**这些已删除的 action（否则点了会报 unknown action）
//   2. 引导文案存在（用户点了要知道怎么办）
//   3. 世界观栏本身的结构还在（下拉、读世界观、挂进总纲区）
console.log('\n=== 架构纠偏：旧产线入口审计 ===')
const wsrc = src.replace(/\r\n/g, '\n')
const legacyAudit = {
  'importWorldBook 已不调用': !wsrc.includes("'importWorldBook'"),
  'worldBible 已不调用': !wsrc.includes("run('worldBible'"),
  'createFromWorldBook 已不调用': !wsrc.includes("'createFromWorldBook'"),
  'outlineNew 已不调用': !wsrc.includes("action: 'outlineNew'"),
  'outlinePick 已不调用': !wsrc.includes("action: 'outlinePick'"),
  'pipeline 已不调用': !wsrc.includes("startJob('pipeline'"),
  '引导文案 worldbookGuide': wsrc.includes('legacy.worldbookGuide'),
  '引导文案 pipelineGuide': wsrc.includes('legacy.pipelineGuide'),
  '引导文案 outlineGuide': wsrc.includes('legacy.outlineGuide'),
  '引导文案 writeGuide': wsrc.includes('legacy.writeGuide'),
}
console.log(' ', Object.entries(legacyAudit).map(([k, v]) => `${k}=${v}`).join(' '))
if (Object.values(legacyAudit).some(v => !v)) {
  console.log('!! 旧产线仍有残留（会报 unknown action 或用户点了没反应）')
  process.exit(1)
}

console.log('\n=== 世界观上游入口审计 ===')
const worldUi = {
  'WorldBookBar 组件': wsrc.includes('function WorldBookBar('),
  '读世界观 kind': wsrc.includes("kind: 'worldbible'"),
  '挂进总纲区': wsrc.includes('worldBar,'),
  '新建书默认 worldbook 模式': wsrc.includes("useState('worldbook')"),
  'WorldBook 下拉': wsrc.includes('const wbPicker'),
  'listWorldBooks 只读动作': wsrc.includes("'listWorldBooks'"),
  'ModelConfigOverlay 组件': wsrc.includes('function ModelConfigOverlay('),
  // 2026-11-11：顶栏「模型配置」按钮已移除（模型是宿主的事，插件不管）。
  // 组件与动作保留但不再挂 UI，所以这里断言「按钮已消失」而不是「存在」。
  '模型配置按钮已移除': !wsrc.includes('setModelCfgOpen(true)'),
  '风格预设下拉': wsrc.includes('stylePreset'),
}
console.log(' ', Object.entries(worldUi).map(([k, v]) => `${k}=${v}`).join(' '))
if (Object.values(worldUi).some(v => !v)) { console.log('!! 世界观入口不全'); process.exit(1) }

// ── 崩溃回归（2026-11-10 白屏事故）：可选字段直接 .replace 会 TypeError → 整页空白 ──
// 实测栈：Array.map → .replace → "Cannot read properties of undefined (reading 'replace')"
// 触发条件：日志列表合并了两个来源（原始文件 mtime / jobList startedAt），
// 渲染时对不存在的字段调 .replace，冒泡到 React 把整个面板打白。
console.log('\n=== 可选字段 .replace 崩溃回归 ===')
// 判定方式：这两个字段的 .replace 必须包在 String(...) 或三元守卫里。
// 直接找「出现 .mtime.replace / .at.replace，但同一行没有 String( 或 ?」的情况。
const hazards = []
for (const line of wsrc.split('\n')) {
  const t = line.trim()
  if (t.startsWith('//') || t.startsWith('*')) continue        // 注释不算
  if (!/(l\.mtime|s\.at)\.replace\(/.test(t)) continue
  const guarded = t.includes('String(') || t.includes('?.') || t.includes('? ')
  if (!guarded) hazards.push(t.slice(0, 80))
}
console.log('  裸 .replace 风险点:', hazards.length ? hazards.join(' ; ') : '无')
if (hazards.length) { console.log('!! 可选字段直接 .replace，会整页白屏'); process.exit(1) }

// ── 参数透传回归（2026-11-10）：onStart 写成 ()=>fn() 会吞掉 regen ──
// 现象：点「重新生成三版总纲」实际走的是普通生成，后端幂等把已有候选全跳过，
// 日志显示「候选A 已存在且完整，跳过生成」，用户以为按钮没用。
console.log('\n=== onStart 参数透传审计 ===')
const swallow = wsrc.includes('onStart: () => void startOutline()')
const passes = wsrc.includes('onStart: regen => void startOutline(regen)')
console.log('  吞参数写法:', swallow, '| 透传写法:', passes)
if (swallow || !passes) {
  console.log('!! onStart 没把 regen 透传给 startOutline，「重新生成」会失效')
  process.exit(1)
}

console.log('\n✅ 工坊 v3 渲染自检通过（三栏工作台 + 流水线 + 空书库 + 模式记忆 + 单本书可删 + 世界观上游入口 + replace 护栏 + regen 透传；双主题/阅读参数/语义 token 合规；hook 数一致）')
process.exit(0)
