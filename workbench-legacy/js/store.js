/* 墨案 · 共享状态（跨文件访问的单一出口）
 *
 * 为什么需要：index.html 拆成多文件后，各模块要共享 curBook / chapters 等状态。
 * 直接靠 <script> 的全局作用域也能跑，但那是隐式的、容易踩坑（重名、加载顺序）。
 * 这里显式声明一个 M（墨案）命名空间，模块往上面挂，别处从上面读。
 *
 * 用法：
 *   M.state.curBook          读当前书
 *   M.fn.renderLeft()        调渲染
 *   M.define('renderLeft',fn) 注册函数（避免重复定义）
 */
(function (global) {
  'use strict';

  const M = global.M || (global.M = {});

  /* 共享状态（可读写） */
  M.state = {
    curBook: '我在南梁写死法',
    curCh: null,
    mode: 'chapters',
    chapters: [],
    archive: null,
    suspense: null,
    allBooks: [],
    selRange: null,
    pendingRewrite: null,
    curMd5: '',
    curTarget: 'work',
    outlineMode: '',
    outlines: null,
    outlineCache: {},
    memoryData: null,
    assetsData: null,
    gateStatus: null,
    tasksData: null,
    tasksFilter: '',
    uiMode: 'write',
    reviewItems: [],
    reviewSel: null,
  };

  /* 函数注册表 */
  M.fn = M.fn || {};

  M.define = function (name, fn) {
    if (M.fn[name] && M.fn[name] !== fn) {
      console.warn('[M] 覆盖已有函数：' + name);
    }
    M.fn[name] = fn;
    return fn;
  };

  M.get = function (name) {
    const fn = M.fn[name];
    if (!fn) throw new Error('[M] 函数未注册：' + name);
    return fn;
  };

  /* 调试：列出已注册的函数 */
  M.list = function () { return Object.keys(M.fn).sort(); };

})(window);
