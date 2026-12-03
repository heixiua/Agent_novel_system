/* 马良页面抓取脚本 v2 —— 粘到马良页面 Console (F12) 回车运行
 * 每点开一个功能/弹窗，跑一次，自动下载一份 JSON 快照到下载目录。
 * 全部抓完后告诉 AI「抓完了」，AI 会读所有快照汇总复刻。
 * Chrome 首次提示 "allow pasting" 时，先输入 allow pasting 回车，再粘贴。
 */
(() => {
  const txt = s => (s == null ? '' : String(s)).replace(/\s+/g, ' ').trim();
  const pick = el => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const attr = n => { try { return el.getAttribute(n) || ''; } catch (e) { return ''; } };
    let val;
    try { val = el.value !== undefined ? String(el.value).slice(0, 100) : undefined; } catch (e) { val = undefined; }
    return {
      tag: (el.tagName || '').toLowerCase(),
      role: attr('role'),
      text: txt(el.textContent).slice(0, 100),
      aria: attr('aria-label'),
      title: attr('title'),
      placeholder: attr('placeholder'),
      value: val,
      cls: (typeof el.className === 'string' ? el.className : '').slice(0, 150),
      box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
      css: { font: cs.fontSize, weight: cs.fontWeight, color: cs.color, bg: cs.backgroundColor,
             radius: cs.borderRadius, pad: cs.padding },
      state: { disabled: !!el.disabled, checked: !!el.checked,
               expanded: attr('aria-expanded') },
    };
  };
  const SEL = 'button,[role="button"],[role="tab"],[role="menuitem"],input,textarea,select,[role="dialog"],[role="menu"],[contenteditable]';
  const visible = [...document.querySelectorAll(SEL)].filter(e => {
    try { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; } catch (e) { return false; }
  });
  const overlays = [...document.querySelectorAll('[role="dialog"],[role="menu"]')]
    .filter(e => { try { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; } catch (x) { return false; } })
    .map(e => txt(e.innerText || e.textContent).slice(0, 6000));
  const out = {
    ts: new Date().toISOString(),
    title: document.title || '',
    url: location.href,
    interactions: visible.map(pick).filter(Boolean),
    overlays,
    bodyText: txt(document.body && document.body.innerText).slice(0, 3000),
  };
  const blob = new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'maliang_' + new Date().toISOString().replace(/[:.]/g, '-') + '.json';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  console.log('✅ 抓取完成：' + visible.length + ' 元素 → ' + a.download);
})();
