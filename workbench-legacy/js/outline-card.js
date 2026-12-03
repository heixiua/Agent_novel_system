/* 墨案 · 章纲编辑卡（像素级对标马良，2026-11-30）
 * 悬浮可拖动 + 核心/扩展信息 tab + 分段字段（章节作用/梗概/规则/场景拍/伏笔...）
 * 数据来自章纲卡 md（/api/readfile），保存复用 /api/edittext（不重造后端）。
 * 依赖全局：curBook / esc / get / post / showToast。
 */
let ocRel = '', ocRaw = '', ocDrag = null;

// 把章纲 md 按 ## 标题切成 {title, body} 段
function ocParse(txt) {
  const parts = [];
  const re = /^##\s+(.+)$/gm;
  let m, last = null, start = 0;
  while ((m = re.exec(txt)) !== null) {
    if (last) parts.push({ title: last.title, body: txt.slice(start, m.index).trim() });
    last = { title: m[1].trim() };
    start = m.index + m[0].length;
  }
  if (last) parts.push({ title: last.title, body: txt.slice(start).trim() });
  return parts;
}
function ocFind(parts, ...keys) {
  return parts.find(p => keys.some(k => p.title.includes(k)));
}
// 精确替换某个 ## 段的 body：只动该段，其它字节原样。
function ocReplaceSeg(raw, segTitle, newBody) {
  if (!segTitle) return raw;
  const escRe = segTitle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp('(^##\\s+' + escRe + '\\s*\\n)([\\s\\S]*?)(?=^##\\s|\\Z)', 'm');
  if (!re.test(raw)) return raw;
  return raw.replace(re, (m, head) => head + '\n' + newBody + '\n\n');
}

// 按马良截图真源：字段= ❖图标+标题+无边框正文流（不拥挤、整卡单滚动）
function ocField(label, body, meta, seg) {
  return `<section class="oc-sec">
    <h4 class="oc-sec-hd"><span class="oc-dia">❖</span>${esc(label)}${meta ? `<span class="oc-meta">${esc(meta)}</span>` : ''}</h4>
    <div class="oc-sec-body" contenteditable="true" data-oclabel="${esc(label)}" data-ocseg="${esc(seg || '')}" spellcheck="false">${esc(body || '').replace(/\n/g, '<br>')}</div>
  </section>`;
}

function ocRenderCore(parts) {
  const pZuoyong = ocFind(parts, '章节作用');
  const pGenggai = ocFind(parts, '章节梗概', '章节总结', '梗概');
  // 注意：不能用 '写手' 做 key——会误命中「二、章节梗概（写手可复述的事实）」
  const pGuize = ocFind(parts, '给写手的硬规则', '硬规则', '规则与规矩');
  const pChangjing = ocFind(parts, '场景拍');
  const pFubi = ocFind(parts, '伏笔');
  const pYuan = ocFind(parts, '元数据');
  let h = '';
  // 章节导航胶囊 + 居中大标题（截图真源）
  h += `<div class="oc-crumbs"><span class="oc-pill">上章</span><span class="oc-pill">${esc(document.getElementById('ocTabLabel')?.textContent || '')}</span></div>`;
  h += `<h2 class="oc-bigtitle">${esc((document.getElementById('ocTabLabel')?.textContent || '').replace(/^\d+\s*·\s*/, ''))}</h2><div class="oc-dot">❖</div>`;
  h += ocField('章节作用', pZuoyong ? pZuoyong.body : '', '', pZuoyong ? pZuoyong.title : '');
  h += ocField('章节总结', pGenggai ? pGenggai.body : '', '', pGenggai ? pGenggai.title : '');
  h += ocField('要写给写手的规则与规矩', pGuize ? pGuize.body : '', '', pGuize ? pGuize.title : '');
  // 场景拍：标题内嵌字数预算（截图：一、堂上（约 600 字））
  h += '<section class="oc-sec"><h4 class="oc-sec-hd"><span class="oc-dia">❖</span>场景拍</h4>';
  if (pChangjing) {
    const beats = pChangjing.body.split(/(?=^###\s)/m).filter(x => x.trim());
    beats.forEach((b, i) => {
      const nl = b.match(/^###\s+(.+)$/m);
      let title = nl ? nl[1].trim() : `拍${i + 1}`;
      const budgetM = title.match(/（约\s*(\d+)\s*字）/);
      const budget = budgetM ? budgetM[1] : '';
      title = title.replace(/（约\s*\d+\s*字）/, '').trim();
      const body = b.replace(/^###\s+.+$/m, '').trim();
      h += `<div class="oc-beat"><h5 class="oc-beat-hd">${esc(title)}<span class="oc-budget" contenteditable="true" data-ocbudget="${i}">${budget ? `（约 ${budget} 字）` : '（约 — 字）'}</span></h5>
        <div class="oc-sec-body" contenteditable="true" data-ocbeat="${i}" spellcheck="false">${esc(body).replace(/\n/g, '<br>')}</div></div>`;
    });
  }
  h += '</section>';
  h += ocField('伏笔', pFubi ? pFubi.body : '', '', pFubi ? pFubi.title : '');
  if (pYuan) h += ocField('元数据', pYuan.body, '', pYuan.title);
  return h;
}
function ocRenderExt(parts) {
  // 扩展信息：放原文里没归到核心的段（如章节目的/交付说明），无则提示
  const coreTitles = ['章节作用','章节总结','章节梗概','硬规则','规则与规矩','场景拍','伏笔','元数据'];
  const ext = parts.filter(p => !coreTitles.some(k => p.title.includes(k)));
  if (!ext.length) return '<div class="empty">本卡暂无扩展信息段。马良扩展信息可放人物出场表/线索进度等，后续按需补。</div>';
  return ext.map(p => ocField(p.title, p.body)).join('');
}

function ocRender() {
  const parts = ocParse(ocRaw);
  const tab = document.querySelector('#outlineCard .oc-tab.on')?.dataset.tab || 'core';
  const body = document.getElementById('ocBody');
  body.innerHTML = tab === 'core' ? ocRenderCore(parts) : ocRenderExt(parts);
}

// 检测历史弹窗（对标马良：极速/深度 tab + 状态/信号筛选 + 历史列表）
async function openGateHistoryCard(n) {
  const card = document.getElementById('outlineCard');
  if (!card) return;
  card.classList.add('show'); card.classList.remove('min');
  document.getElementById('ocTabLabel').textContent = `检测历史 · 第${n}章`;
  ['ocHandoff','ocAiFill','ocSave','ocDelete'].forEach(id=>{const e=document.getElementById(id);if(e)e.style.display='none';});
  const g = await get('/api/gate_status/' + encodeURIComponent(curBook));
  const rows = (g.chapters||[]).filter(x => !n || x.n === n);
  const body = document.getElementById('ocBody');
  let h = '<div style="display:flex;gap:8px;margin-bottom:10px">'+
          '<button class="oc-tab2 on">极速检测</button><button class="oc-tab2">深度检测</button></div>';
  h += '<div class="oc-filter"><span>状态</span><select><option>全部</option><option>成功</option><option>失败</option></select>'+
       '<span>信号</span><select><option>全部</option><option>疑似／高信号</option></select></div>';
  h += '<div style="font-size:11px;color:var(--ink-3);margin-bottom:8px">查看检测记录及原报告，结果仅供人工复核。</div>';
  if (!rows.length) h += '<div class="empty">该章暂无检测记录</div>';
  rows.forEach(x => {
    const bad = (x.p0||0)>0 || (x.p1||0)>0;
    h += `<div class="oc-hist"><b>第${x.n}章</b> · ${bad?'⚠ 不可放行':'✓ 通过'} · P0=${x.p0||0} P1=${x.p1||0} P2=${x.p2||0}<br>
          <span style="color:var(--ink-3);font-size:11px">${esc(x.verdict||'')} ${esc(x.when||'')}</span></div>`;
  });
  body.innerHTML = h;
  body.querySelectorAll('.oc-tab2').forEach(b => b.onclick = () => {
    body.querySelectorAll('.oc-tab2').forEach(x=>x.classList.remove('on')); b.classList.add('on');
  });
}

// 本章档案弹窗（对标马良"档案员按正文整理，标依据旧版本"）：复用 outlineCard 悬浮可拖动容器
async function openDossierCard(n) {
  const card = document.getElementById('outlineCard');
  if (!card) return;
  card.classList.add('show'); card.classList.remove('min');
  document.getElementById('ocTabLabel').textContent = `第${n}章 · 档案`;
  const d = await get('/api/dossier/' + encodeURIComponent(curBook) + '/' + n);
  const body = document.getElementById('ocBody');
  body.innerHTML = d.ok
    ? `<div class="oc-field"><div class="oc-field-hd"><b>本章事实账（档案员按正文整理 · 只读）</b></div>
       <textarea readonly spellcheck="false">${esc(d.text || '（空）')}</textarea></div>`
    : `<div class="empty">${esc(d.error || '无该章档案')}</div>`;
  body.querySelectorAll('textarea').forEach(ta => { ta.style.height='auto'; ta.style.height=ta.scrollHeight+'px'; });
  // 隐藏不适用的顶栏按钮（档案只读：交给助手/补全/保存无意义）
  ['ocHandoff','ocAiFill','ocSave','ocDelete'].forEach(id=>{const e=document.getElementById(id);if(e)e.style.display='none';});
}

async function openOutlineCard(rel, name) {
  // 打开章纲卡时恢复顶栏按钮
  ['ocHandoff','ocAiFill','ocSave','ocDelete'].forEach(id=>{const e=document.getElementById(id);if(e)e.style.display='';});
  const card = document.getElementById('outlineCard');
  if (!card) return;
  card.classList.add('show');
  card.classList.remove('min');
  document.getElementById('ocTabLabel').textContent = (name || '章纲').replace(/\s+/g, ' ').slice(0, 18);
  let fullRel = rel;
  if (!/^(outlines|materials|bible|canon|dna|档案)\//.test(rel)) {
    if (/^(01_大纲与规划|02_章纲卡)\//.test(rel)) fullRel = 'outlines/' + rel;
  }
  ocRel = fullRel;
  const d = await get('/api/readfile/' + encodeURIComponent(curBook) + '?rel=' + encodeURIComponent(fullRel));
  ocRaw = d.text || '';
  ocRender();
}

document.addEventListener('DOMContentLoaded', () => {
  const card = document.getElementById('outlineCard');
  if (!card) return;
  // 拖动（对齐马良：悬浮可拖动）
  const hd = document.getElementById('ocHd');
  hd.addEventListener('mousedown', e => {
    if (e.target.closest('button, .oc-tab')) return;
    const r = card.getBoundingClientRect();
    ocDrag = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    card.style.willChange = 'left,top'; e.preventDefault();
  });
  document.addEventListener('mousemove', e => {
    if (!ocDrag) return;
    if (ocDrag.raf) cancelAnimationFrame(ocDrag.raf);
    ocDrag.raf = requestAnimationFrame(() => {
      card.style.left = Math.max(0, Math.min(window.innerWidth - card.offsetWidth, e.clientX - ocDrag.dx)) + 'px';
      card.style.top = Math.max(0, Math.min(window.innerHeight - 46, e.clientY - ocDrag.dy)) + 'px';
    });
  });
  document.addEventListener('mouseup', () => { if (ocDrag) { ocDrag = null; card.style.willChange = 'auto'; } });
  // tab 切换
  document.querySelectorAll('#outlineCard .oc-tab').forEach(t => t.onclick = () => {
    document.querySelectorAll('#outlineCard .oc-tab').forEach(x => x.classList.remove('on'));
    t.classList.add('on'); ocRender();
  });
  // 关闭/最小化
  document.getElementById('ocClose').onclick = () => card.classList.remove('show');
  document.getElementById('ocMin').onclick = () => card.classList.toggle('min');
  document.getElementById('ocCancel').onclick = () => { ocRaw = ocRaw; ocRender(); card.classList.remove('show'); };
  // 保存：精确段替换——只替换被编辑的 ## 段的 body，其它字节原样保留（零丢失）
  document.getElementById('ocSave').onclick = async () => {
    let rebuilt = ocRaw;
    // 普通字段：contenteditable → innerText，按 data-ocseg 精确替换
    document.querySelectorAll('#outlineCard [data-ocseg]').forEach(el => {
      const seg = el.dataset.ocseg;
      if (!seg) return;
      rebuilt = ocReplaceSeg(rebuilt, seg, (el.innerText || '').trim());
    });
    // 场景拍：整段替换（含字数预算写回标题）
    const beatEls = [...document.querySelectorAll('#outlineCard [data-ocbeat]')];
    if (beatEls.length) {
      const spPart = ocParse(ocRaw).find(p => p.title.includes('场景拍'));
      if (spPart) {
        const oldBeats = spPart.body.split(/(?=^###\s)/m).filter(x => x.trim());
        const newBody = beatEls.map((el, i) => {
          const nl = (oldBeats[i] || '').match(/^###\s+(.+)$/m);
          let title = nl ? nl[1].trim() : `拍${i + 1}`;
          title = title.replace(/（约\s*\d+\s*字）/, '').trim();
          const bEl = document.querySelector(`#outlineCard [data-ocbudget="${i}"]`);
          const m = (bEl?.innerText || '').match(/(\d+)/);
          const budget = m ? m[1] : '';
          return `### ${title}${budget ? `（约 ${budget} 字）` : ''}\n${(el.innerText || '').trim()}`;
        }).join('\n\n');
        rebuilt = ocReplaceSeg(rebuilt, spPart.title, newBody);
      }
    }
    const r = await post('/api/edittext/' + encodeURIComponent(curBook),
      { rel: ocRel, text: rebuilt });
    if (r.ok) { ocRaw = rebuilt; ocRender(); showToast('章纲已保存（备份+审计）'); }
    else showToast('保存失败：' + (r.error || '未知'));
  };
  // 交给助手 / AI补全 / 删除：占位（不假装有功能），点给提示
  document.getElementById('ocHandoff').onclick = () => showToast('交给助手：待接 /api/asset_draft（已有生成能力，未接此按钮）');
  document.getElementById('ocAiFill').onclick = () => showToast('AI智能补全：待接 /api/asset_draft（已有生成能力，未接此按钮）');
  document.getElementById('ocDelete').onclick = () => showToast('删除章纲：为安全不在此处直接删，请用左栏章纲右键菜单');
});
