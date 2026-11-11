// 模拟宿主浏览器端加载 client.js：验证入口能注册成功、不抛错、slot 注册到位
import fs from 'node:fs'
import vm from 'node:vm'

const src = fs.readFileSync('./client.js', 'utf8')

const registrations = []
const injected = []
let loadedFactory = null
let loadedId = null

// 最小 React 桩：只需要 createElement 与 hooks 的静态存在
const React = {
  createElement: (type, props, ...children) => ({ type, props, children }),
  useState: initial => [typeof initial === 'function' ? initial() : initial, () => {}],
  useEffect: () => {},
  useMemo: fn => fn(),
  useCallback: fn => fn,
  useRef: value => ({ current: value }),
  useSyncExternalStore: () => undefined,
}

const sandbox = {
  window: {
    __ModuleLoader__: {
      load(entry) {
        loadedId = entry.id
        loadedFactory = entry.factory
      },
    },
  },
  navigator: { language: 'zh-CN' },
  document: {
    head: { appendChild() {} },
    getElementById: () => null,
    createElement: () => ({ set textContent(v) {}, set id(v) {}, dataset: {} }),
  },
  console,
  setTimeout: () => 0,
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
  fetch: async () => ({ text: async () => '{"ok":true,"data":{}}' }),
  AbortController: class { constructor() { this.signal = null } abort() {} },
  URL,
  JSON,
  Date,
  Math,
  Number,
  String,
  Object,
  Array,
  Promise,
  Error,
  Map,
  Set,
  RegExp,
}
sandbox.globalThis = sandbox
sandbox.self = sandbox.window

const context = vm.createContext(sandbox)
vm.runInContext(src, context, { filename: 'client.js' })

console.log('=== 1. loader.load 被调用 ===')
console.log('id:', loadedId)
if (loadedId !== 'dsh-novel-studio') {
  console.log('!! id 与包名不一致，会导致 duplicate factory registration')
  process.exitCode = 1
}

console.log('\n=== 2. factory 可执行 ===')
if (typeof loadedFactory !== 'function') {
  console.log('!! factory 不是函数')
  process.exit(1)
}
const mod = loadedFactory(require => {
  if (require === 'react') return React
  throw new Error(`unexpected require: ${require}`)
})
console.log('factory 返回:', Object.keys(mod))

console.log('\n=== 3. inject 声明（决定能否被激活）===')
console.log('inject =', JSON.stringify(mod.inject))
if (!Array.isArray(mod.inject) || !mod.inject.includes('slots')) {
  console.log('!! 缺 inject: [slots]，web boot 会判定 entry 未激活')
  process.exitCode = 1
}

console.log('\n=== 4. apply 执行（用假 ctx 记录注册）===')
const ctx = {
  slots: {
    inject(name, fn) {
      injected.push(name)
      fn()
    },
    register(options, component) {
      registrations.push({
        name: options.name,
        id: options.id,
        key: options.key,
        order: options.order,
        label: typeof options.label === 'function' ? options.label() : options.label,
        componentType: typeof component,
      })
    },
  },
}

try {
  mod.apply(ctx)
} catch (error) {
  console.log('!! apply 抛错:', error.message)
  process.exit(1)
}

console.log('inject 的槽:', injected.join(', '))
console.log('注册:')
for (const r of registrations) {
  console.log(' ', JSON.stringify(r))
}

console.log('\n=== 5. 断言 ===')
const panel = registrations.find(r => r.name === 'sidebar.panellist')
const main = registrations.find(r => r.name === 'main')
let ok = true
if (!panel) { console.log('!! 没有注册 sidebar.panellist'); ok = false }
else {
  if (!panel.label) { console.log('!! sidebar.panellist 缺 label，行会空白'); ok = false }
  else console.log('OK 侧栏行 label =', panel.label)
  if (!panel.id) { console.log('!! sidebar.panellist 缺 id'); ok = false }
}
if (!main) { console.log('!! 没有注册 main'); ok = false }
else if (!main.key) { console.log('!! main 缺 key'); ok = false }
else console.log('OK main key =', main.key)

console.log(ok ? '\n✅ client 半契约全部通过' : '\n❌ 有问题')
process.exit(ok ? 0 : 1)
