// 工坊 v3 预览：把真实的 GamePanel（三栏工作台）渲染成静态 HTML，
// 分别生成【浅色纸感】与【深色墨色】两张，用于肉眼验收视觉效果。
// 用最小 React 桩递归展开 vnode → HTML；CSS 直接取 client.js 里的真实常量。
import fs from 'node:fs'
import vm from 'node:vm'

const src = fs.readFileSync('./client.js', 'utf8').replace(/\r\n/g, '\n')

const NODES = [
  { id:'CHAR_001', code:'CHAR_001', name:'林渊', kind:'character', type:'主角', first:1, last:7, status:'active', owner:'', description:'听觉剥夺，换来「看见情绪的颜色」；甜味正在流失。', attrs:{ '失去':'听觉','换来':'显形' } },
  { id:'CHAR_002', code:'CHAR_002', name:'顾轻舟', kind:'character', type:'配角', first:1, last:5, status:'active', owner:'', description:'', attrs:{} },
  { id:'CHAR_003', code:'CHAR_003', name:'秦烈', kind:'character', type:'配角', first:1, last:6, status:'active', owner:'', description:'', attrs:{} },
  { id:'CHAR_004', code:'CHAR_004', name:'小桃', kind:'character', type:'配角', first:5, last:7, status:'active', owner:'', description:'', attrs:{ '失去':'边界感','换来':'嗅骨' } },
  { id:'CHAR_005', code:'CHAR_005', name:'沈孤鸿', kind:'character', type:'配角', first:2, last:6, status:'active', owner:'', description:'', attrs:{} },
  { id:'CHAR_011', code:'CHAR_011', name:'江寒衣', kind:'character', type:'配角', first:8, last:8, status:'active', owner:'', description:'', attrs:{} },
  { id:'ghost:锈', code:'', name:'锈', kind:'character', type:'', first:0, last:0, status:'active', owner:'', description:'', attrs:{}, ghost:true, factCount:2 },
  { id:'ART_001', code:'ART_001', name:'稳定剂', kind:'artifact', type:'丹药', first:1, last:7, status:'active', owner:'林渊', description:'', attrs:{} },
  { id:'ART_002', code:'ART_002', name:'大白兔奶糖', kind:'artifact', type:'材料', first:1, last:7, status:'active', owner:'林渊', description:'', attrs:{} },
  { id:'ART_004', code:'ART_004', name:'豆浆', kind:'artifact', type:'材料', first:1, last:7, status:'active', owner:'林渊', description:'', attrs:{} },
  { id:'ART_005', code:'ART_005', name:'黄色糖', kind:'artifact', type:'材料', first:7, last:7, status:'active', owner:'林渊', description:'', attrs:{} },
]
const EDGES = [
  { id:'R1', code:'R1', from:'林渊', to:'秦烈', relation:'兄弟', chapter:6 },
  { id:'R2', code:'R2', from:'林渊', to:'顾轻舟', relation:'被观察/被保护', chapter:5 },
  { id:'R3', code:'R3', from:'林渊', to:'锈', relation:'镜中人·共生', chapter:3 },
]
const FS = [
  { id:'V01', content:'糖纸的甜味还能撑几秒', type:'主线', status:'active', planted:1, mentioned:'', resolved:0, related:['林渊'], gapChapters:6, expired:false, revealedToReader:true },
  { id:'V02', content:'虎口伤疤的痛觉归零', type:'主线', status:'active', planted:1, mentioned:'3', resolved:0, related:['林渊'], gapChapters:4, expired:false, revealedToReader:true },
  { id:'V03', content:'小桃能闻到死人的味道', type:'情感', status:'mentioned', planted:3, mentioned:'7', resolved:0, related:['小桃','林渊'], gapChapters:0, expired:false, revealedToReader:true },
  { id:'V07_01', content:'母亲的寻人启事', type:'主线', status:'active', planted:1, mentioned:'', resolved:0, related:['林渊'], gapChapters:6, expired:false, revealedToReader:false },
  { id:'F019', content:'研究所有人想提前处理林渊', type:'世界观', status:'resolved', planted:2, mentioned:'4', resolved:5, related:['顾轻舟'], gapChapters:0, expired:false, revealedToReader:true },
]
const PLANS = [
  { id:1, chapter:7, entity_name:'秦烈', entity_code:'', kind:'wound', kind_label:'挂彩', detail:'秦烈左臂骨折挂彩', check_words:'秦烈,左臂,骨折', source:'planned', applied:false, beat:'' },
  { id:2, chapter:7, entity_name:'小桃', entity_code:'', kind:'gain', kind_label:'获得', detail:'小桃递给林渊一颗糖，甜味只停留三秒', check_words:'小桃,糖,甜味', source:'planned', applied:true, beat:'' },
]
const GAME = {
  ok:true, book:'九曲锈河', chapter:7,
  nodes:NODES, edges:EDGES, foreshadows:FS, plans:PLANS,
  summary:{ chapter:7, total:2, applied:1, pending:1 },
  kinds:{ wound:'挂彩', gain:'获得', lose:'失去', status:'状态', equip:'装备', foreshadow:'伏笔', event:'事件' },
}
const TIMELINE = [
  { id:1, chapter:1, kind:'lose', kind_label:'失去', entity_name:'林渊', detail:'听觉剥夺，开始看见情绪的颜色', applied:true },
  { id:2, chapter:3, kind:'status', kind_label:'状态', entity_name:'林渊', detail:'虎口痛觉归零，锈第一次开口', applied:true },
  { id:3, chapter:7, kind:'gain', kind_label:'获得', entity_name:'林渊', detail:'小桃递来黄色糖，甜味停留三秒', applied:true },
]
const BOOKS = { books:[{ name:'九曲锈河', active:true }], active:'九曲锈河' }
const CHAPTERS = [1,2,3,4,5,6,7].map(n => ({ chapter:n, kind: n<=5?'final':'draft' }))

// ── 最小 React ──
const stateSlots = new Map()
let slotCursor = 0, currentOwner = 'root'
function resetCursor(o) { slotCursor = 0; currentOwner = o || 'root' }
const React = {
  // 真实 React 把 children 同时放进 props.children；桩必须照做，
  // 否则 NvPanel 里 `const { children } = props` 拿到 undefined（预览里面板内容全空）。
  createElement: (type, props, ...children) => {
    const flat = children.flat(4)
    return { type, props: { ...(props || {}), children: flat.length ? flat : (props && props.children) }, children: flat }
  },
  useState(initial) {
    const i = slotCursor++, k = currentOwner + '#' + i
    if (!stateSlots.has(k)) stateSlots.set(k, typeof initial === 'function' ? initial() : initial)
    return [stateSlots.get(k), v => { const c = stateSlots.get(k); stateSlots.set(k, typeof v === 'function' ? v(c) : v) }]
  },
  useEffect: () => {}, useMemo: fn => fn(), useCallback: fn => fn,
  useRef: v => ({ current: v }), useSyncExternalStore: (_s, g) => g(),
}

function buildSeeds(expanded) {
  const s = new Map()
  s.set('root#0', true)                 // NovelPanel.gameMode
  s.set('root#1', BOOKS)                // books
  s.set('root#6', false)                // loading
  // 每个 NvPanel 实例的 useState(open)，owner 用 'NvPanel:<id>' 区分
  if (expanded) for (const id of ['roster','quests','desk','pathc']) s.set(`NvPanel:${id}#0`, true)
  // GamePanel: 0 game,1 err,2 loading,3 selected,4 entityDetail,5 timeline,6 guideOpen,7 readingChapter
  s.set('GamePanel#0', GAME)
  s.set('GamePanel#1', null)
  s.set('GamePanel#2', false)
  s.set('GamePanel#3', NODES[0])
  s.set('GamePanel#4', { code:'CHAR_001', name:'林渊', facts:[], history:[] })
  s.set('GamePanel#5', TIMELINE)
  s.set('GamePanel#6', false)
  s.set('GamePanel#7', 7)
  // ChapterReader: 0 doc,1 loading,2 readErr
  s.set('ChapterReader#0', {
    ok:true, chapter:7, file:'第07章.md', chineseChars: 4294,
    text:'# 第7章 小桃的直觉\n\n后厨排风扇在头顶低鸣，频率缓慢得近乎催眠。林渊将洗净的试管倒扣入架，玻璃轻碰，在空旷中显出些许尖锐。\n\n小桃推门进来，袖口还沾着糖霜。她说她闻得到他身上的味道，越来越淡了，像一件洗过太多次的旧衣服，颜色都褪到了近乎透明。\n\n林渊没有回答。他只是把那张糖纸折好，重新塞回口袋最里层——那里已经攒了七八张，每一张都空着，每一张都曾经甜过三秒。\n\n窗外的雨停在半途，像谁把一句话咽了回去。他抬起手，指腹擦过虎口那道旧疤，什么感觉都没有。这很好，他对自己说，至少这一次，是彻底没有。\n\n「你今天，比昨天更像个死人一点。」小桃忽然说，声音很轻，像怕惊动什么。\n\n他终于转过头，看她。镜子里那个轮廓也正看着他，嘴角缓缓勾起，比他自己的表情慢了半拍。',
  })
  s.set('ChapterReader#1', false)
  s.set('ChapterReader#2', null)
  // NvPanel 默认折叠（渐进披露）：让第一个「队伍」面板展开以展示角色卡
  // NvPanel 的 useState 是共享 owner 'NvPanel' 的 slot 0（每次调用独立，但桩按 owner+index 会冲突）
  // → 用 owner 名区分不可行，改：全部保持折叠，展示「摘要」状态，符合默认渐进披露
  return s
}

const sandbox = {
  window:{ __ModuleLoader__:{ load(){} } }, navigator:{ language:'zh-CN' },
  document:{ head:{ appendChild(){} }, getElementById:()=>null, createElement:()=>({ set textContent(v){}, set id(v){}, dataset:{} }) },
  console, setTimeout:()=>0, clearTimeout:()=>{}, setInterval:()=>0, clearInterval:()=>{},
  fetch: async () => ({ text: async () => '{"ok":true,"data":{}}' }),
  AbortController: class { constructor(){ this.signal=null } abort(){} },
  URL, JSON, Date, Math, Number, String, Object, Array, Promise, Error, Map, Set, RegExp,
}
sandbox.globalThis = sandbox; sandbox.self = sandbox.window
const context = vm.createContext(sandbox)
vm.runInContext(src, context, { filename:'client.js' })
let factory = null
sandbox.window.__ModuleLoader__.load = e => { factory = e.factory }
vm.runInContext(src, context, { filename:'client.js' })
const mod = factory(r => { if (r==='react') return React; throw new Error('bad require '+r) })
let Panel = null
mod.apply({ slots:{ inject(_n,f){ f() }, register(o,c){ if(o.name==='main'&&o.key==='novel-studio') Panel=c } } })

// ── vnode → HTML ──
const ESC = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')
function attrs(p) {
  let s = ''
  if (p.className) s += ` class="${ESC(p.className)}"`
  if (p.title) s += ` title="${ESC(p.title)}"`
  if (p.style && typeof p.style === 'object') {
    const css = Object.entries(p.style).map(([k,v]) => `${k.replace(/[A-Z]/g,m=>'-'+m.toLowerCase())}:${v}`).join(';')
    s += ` style="${ESC(css)}"`
  }
  if (p.value !== undefined) s += ` value="${ESC(p.value)}"`
  if (p.placeholder) s += ` placeholder="${ESC(p.placeholder)}"`
  if (p.disabled) s += ' disabled'
  return s
}
function toHtml(v, depth=0) {
  if (v == null || v === false || v === true || depth > 80) return ''
  if (Array.isArray(v)) return v.map(x => toHtml(x, depth+1)).join('')
  if (typeof v === 'string' || typeof v === 'number') return ESC(v)
  if (typeof v !== 'object') return ''
  if (typeof v.type === 'function') {
    const so = currentOwner, sc = slotCursor
    // NvPanel 各实例要独立 state：用 props.id 作 owner 后缀，避免共享 slot
    const owner = v.type.name === 'NvPanel' && v.props && v.props.id
      ? 'NvPanel:' + v.props.id
      : (v.type.name || 'anon')
    resetCursor(owner)
    let out
    try { out = v.type(v.props || {}) } catch(e) { currentOwner=so; slotCursor=sc; return `<span style="color:red">ERR ${ESC(e.message)}</span>` }
    const html = toHtml(out, depth+1)
    currentOwner = so; slotCursor = sc
    return html
  }
  const tag = typeof v.type === 'string' ? v.type : 'div'
  const voidTags = ['input','br','hr','img','meta','link']
  if (voidTags.includes(tag)) return `<${tag}${attrs(v.props)}>`
  const kids = (v.children && v.children.length) ? v.children : (v.props && v.props.children)
  return `<${tag}${attrs(v.props)}>${toHtml(kids, depth+1)}</${tag}>`
}

function render(expanded) {
  stateSlots.clear()
  for (const [k, v] of buildSeeds(expanded)) stateSlots.set(k, v)
  resetCursor('root')
  const vnode = Panel({})
  return toHtml(vnode)
}
const panelHtml = render(false)
const panelHtmlExpanded = render(true)

// 提取真实 CSS
const ci = src.indexOf('const CSS = `')
const ce = src.indexOf('\n`\n\n    // ---------------------------------------------------------------- store', ci)
const CSS = ce > ci ? src.slice(ci + 'const CSS = `'.length, ce) : ''

function makeHtml(theme, body) {
  const bodyAttr = theme === 'dark' ? ' data-ds-dark-theme' : ''
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>小说工坊 v3 · ${theme === 'dark' ? '深色墨色' : '浅色纸感'}</title>
<style>
html,body{margin:0;padding:0;font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif;}
#frame{width:1280px;min-height:920px;overflow:visible;background:var(--nv-bg);}
${CSS}
</style></head><body${bodyAttr}><div id="frame">${body}</div></body></html>`
}

for (const theme of ['light','dark']) {
  const out = `./_preview_v3_${theme}.html`
  fs.writeFileSync(out, makeHtml(theme, panelHtml), 'utf8')
  console.log('已生成', out)
}
// 第三张：浅色 + 右栏全部展开（验收折叠面板内的队伍/任务/导演台组件）
fs.writeFileSync('./_preview_v3_expanded.html', makeHtml('light', panelHtmlExpanded), 'utf8')
console.log('已生成 ./_preview_v3_expanded.html（展开态）')
console.log('ERR 标记:', (panelHtmlExpanded.match(/ERR /g)||[]).length)
