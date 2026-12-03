/* 墨案 · 装配快照（P10，2026-11-30）
 * 回答"写这一章到底喂了AI什么"：调 /api/context-assemble 拿真实装配快照，
 * 分项字节/缺口/预算可视化。勾选类别=实时推演"只装这些的总字节/是否超预算"
 * （纯前端计算，不改后端装配——勾选有真实反馈，不做假开关）。
 * 依赖全局：curBook / curCh / esc / get。
 */
let ctxData = null;
const ctxChecked = new Set();

function ctxBytesBar(bytes, max) {
  const pct = max ? Math.min(100, Math.round(bytes / max * 100)) : 0;
  return `<span class="ctx-bar"><i style="width:${pct}%"></i></span>`;
}

function ctxRenderParts() {
  if (!ctxData || !ctxData.ok) return;
  const box = document.getElementById('ctxBody');
  const parts = ctxData.parts || [];
  const maxBytes = Math.max(1, ...parts.map(p => p.bytes || 0));

  const rows = parts.map((p, i) => {
    const on = ctxChecked.has(i);
    const missing = p.missing;
    return `<label class="ctx-row ${missing ? 'miss' : ''}">
      <input type="checkbox" data-i="${i}" ${on ? 'checked' : ''}>
      <span class="ctx-lbl">${esc(p.label)}</span>
      <span class="ctx-flag ${missing ? 'no' : 'yes'}">${missing ? '缺' : '有'}</span>
      ${ctxBytesBar(p.bytes || 0, maxBytes)}
      <span class="ctx-bytes">${(p.bytes || 0).toLocaleString()}B</span>
      <span class="ctx-src" title="${esc(p.src || '')}">${esc(p.src || '')}</span>
    </label>`;
  }).join('');

  const selBytes = parts.reduce((s, p, i) => s + (ctxChecked.has(i) ? (p.bytes || 0) : 0), 0);
  const budget = ctxData.budget || 0;
  const over = selBytes > budget;
  const gaps = ctxData.missing || [];

  box.innerHTML = `
    <div class="ctx-sum ${over ? 'over' : ''}">
      <b>${selBytes.toLocaleString()}B</b> / 预算 ${budget.toLocaleString()}B
      <span class="ctx-verdict">${over ? '超预算（需精简）' : '在预算内'}</span>
    </div>
    ${rows}
    ${gaps.length ? `<div class="ctx-gaps"><b>缺口 ${gaps.length} 项 · 写手需人工补或标注不知道，禁止臆测：</b>
      ${gaps.map(g => `<div>- ${esc(g.part)}：${esc(g.reason)}</div>`).join('')}</div>` : ''}
    <div class="ctx-rules">
      ① 只装写这章真正需要的（目标 &lt; 8KB，实测曾灌 42K 是反面）<br>
      ② 标「缺」的项不静默塞废稿，如实报缺<br>
      ③ 勾选只推演字节，不改本次实际装配（真装配由写章流程决定）
    </div>
    <div class="ctx-actions">
      <button class="btn ghost" id="ctxFull">查看装配正文</button>
      <span class="ctx-note">${esc(ctxData.book)} 第 ${ctxData.chapter} 章</span>
    </div>`;

  box.querySelectorAll('input[data-i]').forEach(el => {
    el.onchange = () => {
      const i = +el.dataset.i;
      if (el.checked) ctxChecked.add(i); else ctxChecked.delete(i);
      ctxRenderParts();  // 重算字节，保持勾选态
    };
  });
  const fullBtn = document.getElementById('ctxFull');
  if (fullBtn) fullBtn.onclick = () => ctxShowFull();
}

async function ctxShowFull() {
  try {
    const r = await get(`/api/context-assemble/${encodeURIComponent(ctxData.book)}/${ctxData.chapter}?full=1`);
    const box = document.getElementById('ctxBody');
    box.innerHTML = `<div class="ctx-fullhd"><button class="btn ghost" id="ctxBack">← 返回分项</button></div>
      <pre class="ctx-full">${esc(r.context || '（无正文）')}</pre>`;
    document.getElementById('ctxBack').onclick = ctxRenderParts;
  } catch (e) {
    document.getElementById('ctxBody').innerHTML = `<div class="empty">读取失败：${esc(e.message || e)}</div>`;
  }
}

async function openContextView() {
  const panel = document.getElementById('ctxPanel');
  if (!panel) return;
  panel.classList.add('show');
  const box = document.getElementById('ctxBody');
  box.innerHTML = '<div class="empty"><span class="spin"></span> 读取装配快照…</div>';
  try {
    const r = await get(`/api/context-assemble/${encodeURIComponent(curBook)}/${curCh || 1}`);
    if (!r.ok) { box.innerHTML = `<div class="empty">失败：${esc(r.error || '未知')}</div>`; return; }
    ctxData = r;
    ctxChecked.clear();
    (r.parts || []).forEach((p, i) => { if (!p.missing) ctxChecked.add(i); });
    ctxRenderParts();
  } catch (e) {
    box.innerHTML = `<div class="empty">失败：${esc(e.message || e)}</div>`;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const btn = document.getElementById('chhContext');
  if (btn) btn.onclick = openContextView;
  const close = document.getElementById('ctxClose');
  if (close) close.onclick = () => document.getElementById('ctxPanel').classList.remove('show');
});
