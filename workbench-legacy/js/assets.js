/* 墨案 · 资产与运行记录
 *
 * 从 index.html 抽出（2026-11-30，M3 拆文件）。
 * 覆盖：资产总览 / AI 生成草稿 / 待审区 / canon 结构化视图 / 运行记录（任务）
 *
 * 跨文件依赖通过 M.state / M.fn 访问（见 js/store.js）。
 */
(function () {
  'use strict';
  const M = window.M;
  const S = M.state;

  /* ---------- 工具 ---------- */
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const get = (u) => fetch(u).then(r => r.json());
  const post = (u, b) => fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) }).then(r => r.json());
  const toast = (msg) => (M.fn.showToast || function () {})(msg);
  const renderLeft = () => (M.fn.renderLeft || function () {})();
  const syncTabs = () => (M.fn.syncTabs || function () {})();

  /* ---------- 资产总览 ---------- */
  async function loadAssets() {
    try {
      const r = await get('/api/assets/' + encodeURIComponent(S.curBook));
      let drafts = [];
      try {
        const d = await get('/api/asset_drafts/' + encodeURIComponent(S.curBook));
        drafts = d.drafts || [];
      } catch (e) {}
      S.assetsData = Object.assign({}, r, { drafts });
    } catch (e) {
      S.assetsData = { assets: [], drafts: [] };
    }
  }

  /* ---------- AI 生成资产草稿 ---------- */
  async function genAssetDraft(kind) {
    const nm = { zhanggang: '章纲卡', character: '人物卡', foreshadow: '伏笔', world: '世界观', xigang: '细纲' }[kind] || kind;
    const ch = S.curCh || 1;
    toast('正在生成' + nm + '…（可在「运行」tab 看进度）');
    try {
      const r = await post('/api/asset_draft/' + encodeURIComponent(S.curBook),
                           { kind, chapter: ch, brief: '' });
      if (r.ok) {
        toast('已生成，去「资产」tab 的待审区看');
        await loadAssets();
        renderLeft();
      } else {
        alert('生成失败：' + (r.error || '未知'));
      }
    } catch (e) {
      alert('生成失败：' + e.message);
    }
  }

  /* ---------- 待审草稿详情 ---------- */
  async function showDraft(file) {
    const v = $('outlineView');
    $('outlineTitle').textContent = '待审草稿 · ' + file;
    $('editorWrap').style.display = 'none';
    v.style.display = 'flex';
    const body = $('outlineBody');
    body.innerHTML = '<div style="padding:16px;color:var(--ink-2)">加载中…</div>';
    try {
      const r = await get('/api/asset_drafts/' + encodeURIComponent(S.curBook) + '?file=' + encodeURIComponent(file));
      if (!r.ok) { body.textContent = '失败：' + (r.error || ''); return; }
      body.innerHTML =
        '<div style="display:flex;gap:10px;align-items:center;margin-bottom:12px;flex-wrap:wrap">' +
        '<span style="font-size:12px;color:var(--ink-2)">这是 AI 草稿，写入前请通读。确认后才会写入真源，旧文件自动备份。</span>' +
        '<span style="margin-left:auto;font-size:12px;color:var(--ink-2)">写入到：</span>' +
        '<input id="adoptTarget" value="' + esc(r.suggest_target || '') + '" style="width:240px;font-size:12px;padding:4px 8px;border:1px solid var(--line);border-radius:4px;background:var(--paper);color:var(--ink)">' +
        '<button class="btn" id="btnAdopt" style="padding:4px 14px;font-size:11px">确认采纳并落盘</button>' +
        '<button class="btn ghost" id="btnDrop" style="padding:4px 10px;font-size:11px">放弃这份草稿</button>' +
        '</div>' +
        '<pre style="white-space:pre-wrap;font-size:13px;line-height:1.8;background:var(--paper);padding:14px 16px;border-radius:6px">' + esc(r.text || '') + '</pre>';
      $('btnAdopt').onclick = async () => {
        const target = $('adoptTarget').value.trim();
        if (!target) { alert('请填写入路径'); return; }
        if (!confirm('确认写入 ' + target + ' ？旧文件会自动备份。')) return;
        const d = await post('/api/asset_adopt/' + encodeURIComponent(S.curBook), { file, target });
        if (d.ok) { toast('已落盘：' + target); await loadAssets(); renderLeft(); }
        else alert('落盘失败：' + (d.error || '未知'));
      };
      $('btnDrop').onclick = async () => {
        if (!confirm('放弃后这份草稿会被移到归档，不能恢复。确认？')) return;
        const d = await post('/api/asset_drafts/' + encodeURIComponent(S.curBook) + '/drop', { file });
        if (d.ok) { toast('已放弃'); await loadAssets(); renderLeft(); }
        else alert('操作失败：' + (d.error || '未知'));
      };
    } catch (e) {
      body.textContent = '失败：' + e.message;
    }
  }

  /* ---------- 资产列表 ---------- */
  async function showAssetList(label) {
    const A = S.assetsData;
    if (!A) return;
    const a = (A.assets || []).find(x => x.label === label);
    if (!a) return;
    const v = $('outlineView');
    v.style.display = 'flex';
    $('outlineTitle').textContent = label + '（' + a.count + ' 个）';
    $('editorWrap').style.display = 'none';
    const body = $('outlineBody');
    if (!a.files || !a.files.length) { body.innerHTML = '<div class="empty">这一类还没有文件</div>'; return; }
    const kb = b => b < 1024 ? b + 'B' : (b / 1024).toFixed(1) + 'K';
    body.innerHTML = a.files.map(f => `
      <div style="padding:10px 0;border-bottom:1px solid var(--line-soft)">
        <div style="display:flex;gap:8px;align-items:baseline">
          <b style="font-size:14px">${esc(f.name)}</b>
          <span style="font-size:11px;color:var(--ink-3)">${kb(f.bytes)} · ${esc(f.mtime)} · ${esc(f.rel)}</span>
          <button class="btn ghost" data-open="${esc(f.rel)}" data-name="${esc(f.name)}" style="margin-left:auto;padding:2px 10px;font-size:11px">看全文</button>
        </div>
      </div>`).join('');
    body.querySelectorAll('[data-open]').forEach(e => {
      e.onclick = () => (M.fn.showOutline || function () {})(e.dataset.open, e.dataset.name);
    });
  }

  /* ---------- canon 结构化视图 ---------- */
  async function showCanon(rel) {
    const f = rel.replace(/^canon\//, '');
    const v = $('outlineView');
    v.style.display = 'flex';
    $('outlineTitle').textContent = f;
    $('editorWrap').style.display = 'none';
    const body = $('outlineBody');
    body.innerHTML = '<div style="color:var(--ink-2)">加载中…</div>';

    try {
      if (f === 'characters.json') {
        const r = await get('/api/people/' + encodeURIComponent(S.curBook));
        if (!r.ok) { body.textContent = '失败：' + (r.error || ''); return; }
        body.innerHTML = `<div style="font-size:13px;color:var(--ink-2);margin-bottom:12px">共 ${r.count} 人　<span style="color:var(--ink-3)">点「编辑」可改，改动自动备份</span></div>` +
          r.items.sort((a, b) => (a.tier || 'Z').localeCompare(b.tier || 'Z') || (a.debut || 999) - (b.debut || 999)).map(c => `
          <div style="padding:12px 0;border-bottom:1px solid var(--line-soft)">
            <div style="display:flex;gap:8px;align-items:baseline">
              <b style="font-size:15px">${esc(c.id || '')}</b>
              <span style="font-size:11px;color:var(--ink-3)">${esc(c.tier || '')}级 · 跨${esc(c.span || '?')}章 · 首出第${c.debut ?? '?'}章</span>
              ${c.hidden_from_ai ? '<span style="font-size:10px;color:var(--danger);border:1px solid var(--danger);border-radius:3px;padding:0 4px">对AI隐藏</span>' : ''}
              ${c.reveal_volume ? `<span style="font-size:10px;color:var(--warm);border:1px solid var(--warm);border-radius:3px;padding:0 4px">第${c.reveal_volume}卷起可见</span>` : ''}
              <button class="btn ghost" data-edit-char="${esc(c.id || '')}" style="margin-left:auto;padding:2px 10px;font-size:11px">编辑</button>
            </div>
            ${c.voice ? `<div style="margin-top:6px;font-size:13px"><b>声纹</b>：${esc(c.voice)}</div>` : ''}
            ${(c.syntax_ban || []).length ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>禁用句式</b>：${c.syntax_ban.map(esc).join('；')}</div>` : ''}
            ${c.trigger ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>触发</b>：${esc(c.trigger)}</div>` : ''}
            ${c.core_desire ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>核心欲望</b>：${esc(c.core_desire)}</div>` : ''}
            ${c.bottom_line ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>底线</b>：${esc(c.bottom_line)}</div>` : ''}
            ${c.fear ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>核心恐惧</b>：${esc(c.fear)}</div>` : ''}
            ${c.decision ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>决策模式</b>：${esc(c.decision)}</div>` : ''}
          </div>`).join('');
        body.querySelectorAll('[data-edit-char]').forEach(e => {
          e.onclick = () => (M.fn.openCharEditor || function () {})(e.dataset.editChar);
        });
        return;
      }

      if (f === 'foreshadow.json') {
        const r = await get('/api/foreshadows/' + encodeURIComponent(S.curBook));
        if (!r.ok) { body.textContent = '失败：' + (r.error || ''); return; }
        const cnt = {};
        r.items.forEach(x => cnt[x.status || '?'] = (cnt[x.status || '?'] || 0) + 1);
        body.innerHTML = `<div style="font-size:13px;color:var(--ink-2);margin-bottom:12px">共 ${r.count} 条　` +
          Object.entries(cnt).map(([k, v]) => `${esc(k)} ${v}`).join(' · ') +
          `　<span style="color:var(--ink-3)">点状态可切换</span></div>` +
          r.items.map(x => `
          <div style="padding:12px 0;border-bottom:1px solid var(--line-soft)">
            <div style="display:flex;gap:8px;align-items:baseline">
              <b style="font-size:14px">${esc(x.id || '')}</b>
              <span style="font-size:11px;color:var(--ink-3)">${esc(x.type || '')} · 埋第${x.planted ?? '?'}章${x.recover ? ` · 回收第${x.recover}章` : ' · 不回收'}</span>
              <select class="fs-status" data-fs="${esc(x.id || '')}" style="margin-left:auto;font-size:11px;font-family:inherit;border:1px solid var(--line);border-radius:4px;padding:2px 6px;background:var(--panel);color:var(--ink-2);cursor:pointer">
                ${['已规划', '已埋', '已埋设', '已回收', '已超期', '已废弃'].map(s => `<option value="${s}"${(x.status || '') === s ? ' selected' : ''}>${s}</option>`).join('')}
              </select>
            </div>
            <div style="margin-top:6px;font-size:13px">${esc(x.content || '')}</div>
            ${x.reader_known ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>读者已知</b>：${esc(x.reader_known)}</div>` : ''}
            ${x.author_answer ? `<div style="margin-top:4px;font-size:12px;color:var(--ink-2)"><b>作者答案</b>：${esc(x.author_answer)}</div>` : ''}
          </div>`).join('');
        body.querySelectorAll('.fs-status').forEach(sel => {
          sel.onchange = async () => {
            const id = sel.dataset.fs, st = sel.value;
            try {
              const res = await post('/api/foreshadow/' + encodeURIComponent(S.curBook) + '/write', { op: 'status', id, status: st });
              if (res.ok) toast(`伏笔 ${id}：${res.from || '?'} → ${res.to || st}`);
              else { alert('切换失败：' + (res.error || '')); await showCanon('canon/foreshadow.json'); }
            } catch (e) { alert('切换失败：' + e.message); }
          };
        });
        return;
      }
    } catch (e) {}

    // 其他 json 走原始转储
    try {
      const t = await get('/api/canonfile/' + encodeURIComponent(S.curBook) + '?file=' + encodeURIComponent(f));
      body.textContent = t.text || JSON.stringify(t, null, 1).slice(0, 20000);
    } catch (e) { body.textContent = '读取失败'; }
  }

  /* ---------- 运行记录（任务） ---------- */
  async function loadTasks() {
    try {
      const qs = S.tasksFilter ? ('?state=' + encodeURIComponent(S.tasksFilter)) : '';
      S.tasksData = await get('/api/tasks' + qs);
    } catch (e) {
      S.tasksData = { stats: {}, tasks: [] };
    }
  }

  async function showTaskDetail(tid) {
    const v = $('outlineView');
    v.style.display = 'flex';
    $('outlineTitle').textContent = '运行详情';
    $('editorWrap').style.display = 'none';
    const body = $('outlineBody');
    body.innerHTML = '<div style="padding:16px;color:var(--ink-2)">加载中…</div>';
    try {
      const r = await get('/api/tasks/' + encodeURIComponent(tid));
      if (!r.ok) { body.textContent = '失败：' + (r.error || ''); return; }
      const t = r.task, evs = r.events || [];
      const fmt = (x) => {
        const d = new Date(x * 1000);
        const p = (n) => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
      };
      let h = `<div style="margin-bottom:14px">
        <div style="font-size:16px;font-weight:600;margin-bottom:6px">${esc(t.title || t.kind)}</div>
        <div style="font-size:12px;color:var(--ink-2)">
          状态 <b>${esc(t.state)}</b> · 进度 ${Math.round((t.progress || 0) * 100)}% · 类型 ${esc(t.kind)}
          ${t.book ? ' · ' + esc(t.book) : ''}${t.chapter ? ' 第' + t.chapter + '章' : ''}
        </div>
        <div style="font-size:11px;color:var(--ink-3);margin-top:4px">
          创建 ${fmt(t.created_at)}${t.finished_at ? ' · 结束 ' + fmt(t.finished_at) : ''}
        </div>
        ${t.error ? `<div style="margin-top:8px;padding:8px 10px;background:var(--danger-soft);color:var(--danger);border-radius:4px;font-size:12px">${esc(t.error)}</div>` : ''}
        ${['paused', 'failed', 'cancelled'].includes(t.state) ? `
          <div style="margin-top:10px;display:flex;gap:8px;align-items:center">
            <button class="btn" id="btnResume" style="padding:5px 14px;font-size:12px">续跑</button>
            <button class="btn ghost" id="btnRetry" style="padding:5px 12px;font-size:12px">重跑</button>
            <span style="font-size:11px;color:var(--ink-3)">续跑继承断点，重跑从零开始</span>
          </div>` : ''}
        ${t.resume_of ? `<div style="margin-top:8px;font-size:11px;color:var(--ink-3)">本任务续自 <a href="#" id="lnkResumeOf" style="color:var(--accent)">${esc(t.resume_of)}</a></div>` : ''}
      </div>`;
      h += '<div style="font-size:13px;font-weight:600;margin-bottom:8px">事件流（' + evs.length + ' 条）</div>';
      h += evs.map(e => `<div style="padding:5px 0;border-bottom:1px solid var(--line-soft);font-size:12px">
        <span style="color:var(--ink-3);font-family:monospace">${fmt(e.ts).slice(11)}</span>
        <span style="margin-left:8px;color:${e.level === 'error' ? 'var(--danger)' : (e.level === 'warn' ? 'var(--warm)' : 'var(--ink-2)')}">[${esc(e.event)}]</span>
        <span style="margin-left:6px">${esc(e.message)}</span></div>`).join('');
      if (t.input && Object.keys(t.input).length) {
        h += '<div style="font-size:13px;font-weight:600;margin:14px 0 6px">输入</div><pre style="font-size:11px;white-space:pre-wrap;background:var(--line-soft);padding:8px;border-radius:4px">' + esc(JSON.stringify(t.input, null, 1)) + '</pre>';
      }
      if (t.result && Object.keys(t.result).length) {
        h += '<div style="font-size:13px;font-weight:600;margin:14px 0 6px">结果</div><pre style="font-size:11px;white-space:pre-wrap;background:var(--line-soft);padding:8px;border-radius:4px">' + esc(JSON.stringify(t.result, null, 1)) + '</pre>';
      }
      // 续跑链
      try {
        const ch = await get('/api/tasks/' + encodeURIComponent(tid) + '/chain');
        if (ch.ok && ch.chain && ch.chain.length > 1) {
          h += '<div style="font-size:13px;font-weight:600;margin:14px 0 6px">续跑链（' + ch.chain.length + ' 段）</div>';
          h += ch.chain.map((c, i) => `<div style="padding:4px 0;font-size:12px;display:flex;gap:8px">
            <span style="color:var(--ink-3);font-family:monospace">${i + 1}.</span>
            <span style="font-family:monospace;color:var(--ink-3)">${esc(c.id.slice(0, 8))}</span>
            <span>${esc(c.state)}</span>
            <span style="color:var(--ink-3)">${Math.round((c.progress || 0) * 100)}%</span>
            <span style="color:var(--ink-2)">${esc(c.title || '')}</span></div>`).join('');
        }
      } catch (e) {}
      body.innerHTML = h;
      const br = $('btnResume');
      if (br) br.onclick = async () => {
        try {
          const rr = await post('/api/tasks/' + encodeURIComponent(tid) + '/resume', {});
          if (rr.ok) { toast('已创建续跑任务 ' + rr.new_task.slice(0, 8)); await loadTasks(); renderLeft(); showTaskDetail(rr.new_task); }
          else alert('续跑失败：' + (rr.error || ''));
        } catch (e) { alert('续跑失败：' + e.message); }
      };
      const bt = $('btnRetry');
      if (bt) bt.onclick = async () => {
        try {
          const rr = await post('/api/tasks/' + encodeURIComponent(tid) + '/retry', {});
          if (rr.ok) { toast('已创建重跑任务 ' + rr.new_task.slice(0, 8)); await loadTasks(); renderLeft(); showTaskDetail(rr.new_task); }
          else alert('重跑失败：' + (rr.error || ''));
        } catch (e) { alert('重跑失败：' + e.message); }
      };
      const lnk = $('lnkResumeOf');
      if (lnk) lnk.onclick = (ev) => { ev.preventDefault(); showTaskDetail(t.resume_of); };
    } catch (e) {
      body.textContent = '失败：' + e.message;
    }
  }

  /* ---------- 导出到 M.fn ---------- */
  M.define('loadAssets', loadAssets);
  M.define('genAssetDraft', genAssetDraft);
  M.define('showDraft', showDraft);
  M.define('showAssetList', showAssetList);
  M.define('showCanon', showCanon);
  M.define('loadTasks', loadTasks);
  M.define('showTaskDetail', showTaskDetail);

})();
