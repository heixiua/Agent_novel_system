/* 墨案 · 左栏面板（章节列表 / 大纲 / 资产 / 运行 / 记忆 / 档案 / 悬念 + 右键菜单）
 *
 * 从 js/app.js 抽出（2026-11-30，M3 拆文件）。
 * 依赖：全局状态（curBook/chapters/mode 等，同 app.js 作用域）
 *       函数：esc / get / post / renderLeft / addMemory / addSuspense / setFsStatus 等
 * 注意：本文件必须在 app.js **之前**加载（app.js 的 init() 会调 renderLeft）。
 */
/* ===== N3 右键菜单（马良式：卷5项 / 章9项）===== */
function closeCtx(){ document.querySelectorAll('.ctxmenu').forEach(e=>e.remove()); }
function openCtx(x,y,items){
  closeCtx();
  const m=document.createElement('div'); m.className='ctxmenu';
  m.innerHTML=items.map(it=>{
    if(it.sep)return '<div class="sep"></div>';
    return `<div class="mi ${it.danger?'danger':''}" data-act="${it.act}">${it.label}${it.mk?`<span class="mk">${it.mk}</span>`:''}</div>`;
  }).join('');
  document.body.appendChild(m);
  // 先放到目标位置再量尺寸，避免读到 0 导致贴左上角
  m.style.left=(x+2)+'px';
  m.style.top=(y+2)+'px';
  const r=m.getBoundingClientRect();
  if(x+r.width>innerWidth-8) m.style.left=Math.max(8, x-r.width-2)+'px';
  if(y+r.height>innerHeight-8) m.style.top=Math.max(8, y-r.height-2)+'px';
  m.querySelectorAll('[data-act]').forEach(e=>e.onclick=()=>{ closeCtx(); items.find(i=>i.act===e.dataset.act)?.fn?.(); });
  setTimeout(()=>document.addEventListener('click',closeCtx,{once:true}),0);
}
function showVolMenu(v,x,y){
  openCtx(x,y,[
    {act:'rename',label:'✎ 重命名卷',fn:()=>alert('卷重命名：待接后端（卷信息存 book.json）')},
    {act:'addch',label:'⊕ 添加章节到此卷',fn:()=>addChapter(v)},
    {sep:1},
    {act:'insUp',label:'⊕ 在此卷上方插入新卷',fn:()=>alert('插入新卷：待接后端')},
    {act:'insDown',label:'⊕ 在此卷下方插入新卷',fn:()=>alert('插入新卷：待接后端')},
    {sep:1},
    {act:'del',label:'🗑 删除此卷',danger:1,fn:()=>alert('删除卷需先清空其中章节')},
  ]);
}
function showChMenu(n,x,y){
  // 对标马良快照实测顺序：重命名/生成标题/工具箱/基准对比/本章档案/上插/下插/检测历史/去AI味/导出txt/删除
  openCtx(x,y,[
    {act:'rename',label:'✎ 重命名章节',fn:()=>alert('重命名：待接后端（改文件名+索引）')},
    {act:'title',label:'生成章节标题',fn:()=>alert('AI生成标题：待接（可用资产tab的AI生成）')},
    {act:'toolbox',label:'⊞ 工具箱',fn:()=>{const t=document.getElementById('mbTools');if(t)t.click();}},
    {act:'baseline',label:'▥ 章节基准对比',fn:()=>{openCh(n).then(()=>document.getElementById('chhBaseline')?.click()||document.getElementById('btnBaseline')?.click());}},
    {act:'dossier',label:'▤ 本章档案',fn:()=>{if(typeof openDossierCard==='function')openDossierCard(n);else{const t=document.querySelector('#subChips .sc[data-legacy="tabArchive"]');if(t)t.click();}}},
    {sep:1},
    {act:'addUp',label:'⊕ 在此章上方添加',fn:()=>addChapterAt(n-1)},
    {act:'addDown',label:'⊕ 在此章下方添加',fn:()=>addChapterAt(n+1)},
    {sep:1},
    {act:'check',label:'✓ AI检测历史',fn:()=>{if(typeof openGateHistoryCard==='function')openGateHistoryCard(n);else checkChapter(n);}},
    {act:'style',label:'◇ 去AI味',fn:()=>{ openCh(n).then(()=>document.getElementById('btnStyle')?.click()); }},
    {act:'export',label:'⬇ 导出本章 txt',mk:'免费',fn:()=>exportChapter(n)},
    {sep:1},
    {act:'del',label:'🗑 删除章节',danger:1,fn:()=>deleteChapter(n)},
  ]);
}
// 章纲 tab 右键菜单（对标马良：卷5项/章纲4项）
function showZgVolMenu(rel,x,y){
  openCtx(x,y,[
    {act:'edit',label:'✎ 编辑卷纲',fn:()=>{const v=document.getElementById('outlineView');if(v)v.style.display='none';showOutline(rel,'卷纲');}},
    {act:'addcard',label:'⊕ 添加章纲到此卷',fn:()=>document.getElementById('zgAdd')?.click()},
    {sep:1},
    {act:'insUp',label:'⊕ 在此卷上方插入新卷',fn:()=>{document.getElementById('volInsert').value='before';document.getElementById('volCreateMask').classList.add('show');}},
    {act:'insDown',label:'⊕ 在此卷下方插入新卷',fn:()=>{document.getElementById('volInsert').value='end';document.getElementById('volCreateMask').classList.add('show');}},
    {sep:1},
    {act:'del',label:'🗑 删除此卷',danger:1,fn:()=>showToast('删除卷需先清空其中章纲（安全保护）')},
  ]);
}
function showZgCardMenu(rel,x,y){
  openCtx(x,y,[
    {act:'edit',label:'✎ 编辑章纲',fn:()=>openOutlineCard(rel,'章纲')},
    {act:'insUp',label:'⊕ 在此之前插入章纲',fn:()=>{document.getElementById('cardInsert').value='start';document.getElementById('cardCreateMask').classList.add('show');}},
    {act:'insDown',label:'⊕ 在此之后插入章纲',fn:()=>{document.getElementById('cardInsert').value='end';document.getElementById('cardCreateMask').classList.add('show');}},
    {sep:1},
    {act:'del',label:'🗑 删除章纲',danger:1,fn:()=>showToast('删除章纲请用左栏批量删除（安全保护）')},
  ]);
}
async function addChapter(v){
  const n=prompt('新建第几章？',''+(chapters.length+1)); if(!n)return;
  try{
    const r=await post('/api/chapter/'+encodeURIComponent(curBook)+'/'+n+'/create',{});
    if(r.ok){ chapters=null; await loadBooks(); alert('已新建第'+n+'章'); }
    else alert('失败：'+(r.error||''));
  }catch(e){ alert('失败：'+e.message); }
}
function addChapterAt(n){ addChapter(n); }
async function deleteChapter(n){
  if(!confirm('确认删除第'+n+'章？会移到归档，可恢复。'))return;
  try{ const r=await post('/api/chapter/'+encodeURIComponent(curBook)+'/'+n+'/delete',{}); if(r.ok){chapters=null;await loadBooks();}else alert('失败：'+(r.error||'')); }catch(e){alert(e.message);}
}
function checkChapter(n){
  openCh(n).then(()=>{ const b=document.getElementById('btnGate'); if(b)b.click(); });
}
function exportChapter(n){
  const c=chapters.find(x=>x.n===n);
  if(!c)return;
  const a=document.createElement('a');
  a.href='/api/chapter/'+encodeURIComponent(curBook)+'/'+n+'/raw';
  a.download='第'+String(n).padStart(2,'0')+'章.txt'; a.click();
}
/* N5：时间线检查（抓日期/时辰/纪年矛盾——能判的那部分逻辑） */
async function checkTimeline(){
  document.getElementById('outlineView').style.display='flex';
  document.getElementById('outlineTitle').textContent='时间线检查';
  document.getElementById('outlineBody').innerHTML='<div style="padding:16px;color:var(--ink-2)">检查中…</div>';
  document.getElementById('editorWrap').style.display='none';
  try{
    const r=await get('/api/timeline/'+encodeURIComponent(curBook));
    if(!r.ok){ document.getElementById('outlineBody').textContent='失败：'+(r.error||''); return; }
    let h='<div style="padding:4px 0 12px;font-size:13px;color:var(--ink-2)">';
    h+=`章节 ${r.chapters.join('/')}　标记来源：Stated ${r.grades.Stated} / Derived ${r.grades.Derived} / Guessed ${r.grades.Guessed}`;
    h+=`</div><div style="font-size:15px;font-weight:600;margin-bottom:10px">判定：${esc(r.verdict)}</div>`;
    if((r.problems||[]).length){
      h+=(r.problems||[]).map(p=>`<div style="margin-bottom:12px;padding:10px 12px;background:${p.level==='P1'?'var(--danger-soft)':'var(--warm-soft)'};border-radius:5px">
        <div style="font-weight:600;color:${p.level==='P1'?'var(--danger)':'var(--warm)'}">[${p.level}] ${esc(p.rule)}</div>
        <div style="font-size:13px;margin:6px 0">${esc(p.detail)}</div>
        <div style="font-size:12px;color:var(--ink-2)">→ ${esc(p.hint)}</div></div>`).join('');
    }else{
      h+='<div style="padding:12px;color:var(--ink-2)">未发现时间标记层面的矛盾。</div>';
    }
    h+='<div style="margin-top:14px;padding-top:10px;border-top:1px solid var(--line-soft);font-size:11px;color:var(--ink-3)">局限：';
    h+=(r.limits||[]).map(l=>'<br>· '+esc(l)).join('')+'</div>';
    document.getElementById('outlineBody').innerHTML=h;
  }catch(e){ document.getElementById('outlineBody').textContent='失败：'+e.message; }
}

function bindToolRow(){  const s=document.getElementById('tbSort'); if(s)s.onclick=()=>{ chapters.sort((a,b)=>a.n-b.n); renderLeft(); };
  const c=document.getElementById('tbCheck'); if(c)c.onclick=async()=>{
    try{
      const g=await get('/api/gate_status/'+encodeURIComponent(curBook));
      gateStatus={}; (g.chapters||[]).forEach(x=>gateStatus[x.n]=x);
      renderLeft();
      const lines=chapters.map(ch=>{
        const x=gateStatus[ch.n];
        return x?`第${ch.n}章  P0=${x.p0||0} P1=${x.p1||0} P2=${x.p2||0}  ${x.verdict||''}  ${x.when||''}`
                :`第${ch.n}章  未检测`;
      });
      const bad=chapters.filter(ch=>{const x=gateStatus[ch.n];return x&&((x.p0||0)>0||(x.p1||0)>0);}).length;
      alert(`全书闸门汇总（${chapters.length}章，${bad}章不可放行）\n\n`+lines.join('\n')+
            '\n\n注：读的是 evidence/ 里已跑过的结果；要重跑某章用该章右键「AI检测历史」。');
    }catch(e){ alert('读取失败：'+e.message); }
  };
  const d=document.getElementById('tbDel'); if(d)d.onclick=()=>toggleBulkSelect();
  const a=document.getElementById('tbArchive'); if(a)a.onclick=()=>{
    const t=document.querySelector('#subChips .sc[data-legacy="tabArchive"]'); if(t)t.click();
  };
  const hp=document.getElementById('tbHelp'); if(hp)hp.onclick=()=>showToast('AI检测：每章右键「检测」或点上方「检测」批量看结果；结果仅供人工复核');
}
/* N3 批量删除：勾选态 */
async function toggleBulkSelect(){
  const box=document.getElementById('leftList');
  const on=box.dataset.bulk==='1';
  if(!on){
    box.dataset.bulk='1';
    box.querySelectorAll('[data-ch]').forEach(e=>{
      if(e.querySelector('.bulk-cb'))return;
      const cb=document.createElement('input');
      cb.type='checkbox'; cb.className='bulk-cb';
      cb.style.marginRight='4px';
      cb.onclick=(ev)=>ev.stopPropagation();
      e.insertBefore(cb, e.firstChild);
    });
    if(!document.getElementById('bulkBar')){
      const bar=document.createElement('div');
      bar.id='bulkBar';
      bar.style.cssText='padding:6px 8px;display:flex;gap:8px;align-items:center;font-size:12px';
      bar.innerHTML='<span style="color:var(--ink-2)">勾选要删的章</span>'+
        '<button class="btn ghost" style="padding:2px 8px;font-size:11px" id="bulkGo">删除选中</button>'+
        '<button class="btn ghost" style="padding:2px 8px;font-size:11px" id="bulkCancel">取消</button>';
      box.insertBefore(bar, box.firstChild);
      document.getElementById('bulkGo').onclick=async()=>{
        const sel=[...box.querySelectorAll('.bulk-cb')].filter(cb=>cb.checked)
          .map(cb=>+cb.closest('[data-ch]').dataset.ch);
        if(!sel.length){alert('没勾选章节');return;}
        if(!confirm('确认删除第 '+sel.join('、')+' 章？会移入归档，可恢复。'))return;
        let okc=0,fail=[];
        for(const n of sel){
          try{ const r=await post('/api/chapter/'+encodeURIComponent(curBook)+'/'+n+'/delete',{});
               if(r.ok)okc++; else fail.push(n+':'+(r.error||'')); }catch(e){ fail.push(n+':'+e.message); }
        }
        alert('已删除 '+okc+' 章'+(fail.length?'\n失败：'+fail.join('; '):''));
        box.dataset.bulk=''; chapters=[]; await init();
      };
      document.getElementById('bulkCancel').onclick=()=>{ box.dataset.bulk=''; renderLeft(); };
    }
  }else{
    box.dataset.bulk=''; renderLeft();
  }
}

function renderLeft(){
  const box=document.getElementById('leftList');
  const sb=document.getElementById('searchBox');
  sb.style.display=(mode==='chapters')?'flex':'none';
  if(mode==='chapters'){
    const q=(document.getElementById('chapterSearch').value||'').trim();
    const list=chapters.filter(c=>!q||String(c.n).includes(q)||String(c.file||'').includes(q));
    const cpv=(typeof bookMeta!=='undefined'&&bookMeta&&bookMeta.chapters_per_volume)||125;
    // 批量操作行：按马良快照实测一比一还原（排序/检测/档案/教程/删除，带文字，11px，按钮约54x28）
    let h='<div class="toolrow" id="chToolRow">'+
      '<span class="tb txt" id="tbSort" title="排序">⇅ 排序</span>'+
      '<span class="tb txt" id="tbCheck" title="检测">◎ 检测</span>'+
      '<span class="tb txt" id="tbArchive" title="全书档案">▤ 档案</span>'+
      '<span class="tb" id="tbHelp" title="查看AI检测教程">?</span>'+
      '<span class="tb txt" id="tbDel" title="删除">⌫ 删除</span>'+
      '</div>';
    if(!list.length){ h+='<div class="empty">无匹配章节</div>'; box.innerHTML=h; return; }
    // 按卷分组
    const vols={};
    list.forEach(c=>{ const v=Math.floor((c.n-1)/cpv)+1; (vols[v]=vols[v]||[]).push(c); });
    const collapsed=window._volCollapsed||(window._volCollapsed={});
    Object.keys(vols).sort((a,b)=>a-b).forEach(v=>{
      const arr=vols[v];
      const isCol=collapsed[v];
      h+=`<div class="vol-hd" data-vol="${v}">
        <span class="vol-caret">${isCol?'▶':'▼'}</span>
        <span class="vol-name">第 ${v} 卷</span>
        <span class="vol-meta">${arr.length} 章</span>
        <span class="vol-more" data-volmenu="${v}">⋯</span></div>`;
      if(!isCol) h+=arr.map(c=>{
        const w=c.words!=null?c.words+'字':(c.bytes!=null?(c.bytes/1024).toFixed(1)+'K':'');
        // N3：检测完成度（闸门状态）
        const gs=(gateStatus&&gateStatus[c.n])||null;
        let flag='';
        if(gs){
          const bad=(gs.p1>0)||(gs.p0>0);
          const lvl=bad?'p1':((gs.p2>0)?'p2':'ok');
          const col=bad?'var(--danger)':((gs.p2>0)?'var(--warm)':'var(--ink-3)');
          const tip=`P0=${gs.p0||0} P1=${gs.p1||0} P2=${gs.p2||0}｜${gs.verdict||''}｜${gs.when||''}`;
          flag=`<span class="gate-flag" title="${esc(tip)}" style="font-size:10px;color:${col};border:1px solid ${col};border-radius:3px;padding:0 4px;margin-left:4px">${bad?'P1×'+gs.p1:(gs.p2>0?'P2×'+gs.p2:'通过')}</span>`;
        }else{
          flag=`<span class="gate-flag" title="未跑闸门" style="font-size:10px;color:var(--ink-3);opacity:.6;margin-left:4px">未检测</span>`;
        }
        return `<div class="item ${c.n===curCh?'on':''}" data-ch="${c.n}" style="padding-left:22px">
          <span>第 ${c.n} 章</span>
          <span class="badge">${w}</span>${flag}
          <span class="ch-more" data-chmenu="${c.n}">⋯</span></div>`;
      }).join('');
    });
    box.innerHTML=h;
    // 折叠卷
    box.querySelectorAll('[data-vol]').forEach(e=>e.onclick=(ev)=>{
      if(ev.target.dataset.volmenu)return;
      const v=e.dataset.vol; collapsed[v]=!collapsed[v]; renderLeft();
    });
    // 章点击
    box.querySelectorAll('[data-ch]').forEach(e=>e.onclick=(ev)=>{
      if(ev.target.dataset.chmenu)return;
      openCh(+e.dataset.ch);
    });
    // 章右键菜单
    box.querySelectorAll('[data-chmenu]').forEach(e=>e.onclick=(ev)=>{
      ev.stopPropagation();
      const r0=e.getBoundingClientRect();
      showChMenu(+e.dataset.chmenu, ev.clientX||r0.left, ev.clientY||r0.bottom);
    });
    // 卷右键菜单
    box.querySelectorAll('[data-volmenu]').forEach(e=>e.onclick=(ev)=>{
      ev.stopPropagation();
      const r0=e.getBoundingClientRect();
      showVolMenu(+e.dataset.volmenu, ev.clientX||r0.left, ev.clientY||r0.bottom);
    });
    // 批量操作
    bindToolRow();
  }else if(mode==='outline'){
    const isVol=outlineMode==='volume';
    if(isVol){
      // 马良式三级结构：全局大纲 → 卷纲/卷弧 → （章纲卡在另一 tab）
      // 修：outlines 本身是 files 数组（loadOutlines 里 r.files 挂 .cards），
      // 旧代码 (outlines||[]).filter 在 outlineMode='chapter' 时对数组能对，
      // 但任何把它当对象的写法都会失败——统一用数组本体。
      const files=Array.isArray(outlines)?outlines:[];
      const spine=files.filter(f=>/总纲/.test(f.name));
      const vols=files.filter(f=>/卷纲|卷弧/.test(f.name));
      let h='<div class="gate-hint" style="padding:8px 8px 4px">全局大纲</div>';
      h+= spine.length
        ? spine.map(f=>`<div class="item" data-outline="${esc(f.rel)}"><span>${esc(f.name)}</span><span class="badge">${(f.bytes/1024).toFixed(1)}K</span></div>`).join('')
        : '<div class="empty" style="padding:6px 8px">暂无大纲内容</div>';
      h+='<div class="gate-hint" style="padding:12px 8px 4px">卷纲 / 卷弧</div>';
      h+= vols.length
        ? vols.map(f=>`<div class="item" data-outline="${esc(f.rel)}"><span>${esc(f.name)}</span><span class="badge">${(f.bytes/1024).toFixed(1)}K</span></div>`).join('')
        : '<div class="empty" style="padding:6px 8px">暂无卷纲</div>';
      box.innerHTML=h;
      box.querySelectorAll('[data-outline]').forEach(e=>e.onclick=()=>showOutline(e.dataset.outline,e.textContent.trim()));
    }else{
      // 马良章纲 tab 三级结构对标落地（2026-11-30）：
      // 全局大纲卡 → 卷卡（卷纲摘要+元信息+展开内容/编辑卷纲）→ 章纲条目（总结+悬念/转折/伏笔）
      const cards=(outlines?.cards)||[];
      const files=Array.isArray(outlines)?outlines:[];
      const spine=files.find(f=>/总纲_定稿|总纲/.test(f.name));
      const volFiles=files.filter(f=>/卷弧/.test(f.name));
      const legacy=files.filter(f=>/细纲/.test(f.name));
      // 马良章纲栏工具行：搜索章纲 + 绿色＋（创建卷/创建章纲）
      let h='<div class="zg-tools"><input id="zgSearch" placeholder="搜索章纲…"><button class="zg-add" id="zgAdd" title="添加卷或章纲">＋</button>'+
            '<div class="zg-addmenu" id="zgAddMenu" style="display:none"><div data-act="vol">创建卷</div><div data-act="card">创建章纲</div></div></div>';
      h+='<div class="gate-hint" style="padding:6px 8px 4px">已加载 '+cards.length+' 个章纲 · 按章</div>';
      // ① 全局大纲卡（马良：暂无大纲内容，点击此处创建 / 有则显示）
      h+='<div class="zg-block"><div class="zg-block-hd">▣ 全局大纲</div>';
      h+=spine?`<div class="item" data-outline="${esc(spine.rel)}"><span>${esc(spine.name)}</span><span class="badge">${(spine.bytes/1024).toFixed(1)}K</span></div>`
               :'<div class="empty" style="padding:4px 8px">暂无大纲内容</div>';
      h+='</div>';
      // ② 卷卡（马良卷纲摘要 + 正文N章·目标·章纲N个·展开内容·编辑卷纲）
      if(volFiles.length){
        h+='<div class="zg-block"><div class="zg-block-hd">▾ 第一卷</div>';
        h+=volFiles.slice(0,2).map(f=>`<div class="item" data-outline="${esc(f.rel)}"><span>${esc(f.name)}</span><span class="badge">${(f.bytes/1024).toFixed(1)}K</span></div>`).join('');
        h+='</div>';
      }
      // ③ 章纲条目（马良：章节总结摘要 + 悬念中/转折中等 + 伏笔清单）
      if(cards.length){
        h+=cards.map(c=>{
          const fids=(c.foreshadow_ids||[]).map(x=>esc(x)).join(' ');
          return `<div class="zg-card" data-outline="${esc(c.rel)}" data-iscard="1">
            <div class="zg-card-hd"><b>${c.n} · 第${c.n}章</b><span class="badge">${(c.bytes/1024).toFixed(1)}K</span></div>
            <div class="zg-meta"><span>悬念 ${esc(c.suspense||'待定')}</span><span>转折 ${esc(c.turn||'待定')}</span><span>${(c.beat_budgets&&c.beat_budgets.length)?('预算 '+c.beat_budgets.join('+')+'字'):'未标预算'}</span></div>
            <div class="zg-tags">${c.has_scenes?'<span class="tag">场景拍</span>':''}${c.has_rules?'<span class="tag">硬规则</span>':''}${c.has_foreshadow?'<span class="tag">伏笔</span>':''}${fids?`<span class="tag">${fids}</span>`:''}</div>
          </div>`;
        }).join('');
      }else{
        h+='<div class="empty" style="padding:6px 8px">暂无章纲卡</div>';
      }
      if(legacy.length){
        h+='<div class="gate-hint" style="padding:12px 8px 4px">旧细纲（只读）</div>';
        h+=legacy.map(f=>`<div class="item" data-outline="${esc(f.rel)}"><span>${esc(f.name)}</span><span class="badge">${(f.bytes/1024).toFixed(1)}K</span></div>`).join('');
      }
      box.innerHTML=h;
      // 右键菜单（对标马良：卷5项/章纲4项）
      box.querySelectorAll('.zg-block .item[data-outline]').forEach(e=>e.oncontextmenu=ev=>{
        ev.preventDefault(); showZgVolMenu(e.dataset.outline, ev.clientX||e.getBoundingClientRect().left, ev.clientY||e.getBoundingClientRect().bottom);
      });
      box.querySelectorAll('.zg-card[data-outline]').forEach(e=>e.oncontextmenu=ev=>{
        ev.preventDefault(); showZgCardMenu(e.dataset.outline, ev.clientX||e.getBoundingClientRect().left, ev.clientY||e.getBoundingClientRect().bottom);
      });
      // 章纲卡 → 悬浮可拖动编辑卡（对标马良）；其它大纲/卷纲仍用全屏只读视图
      box.querySelectorAll('[data-outline]').forEach(e=>e.onclick=()=>{
        if(e.dataset.iscard==='1' && typeof openOutlineCard==='function'){
          openOutlineCard(e.dataset.outline, e.querySelector('.zg-card-hd')?.innerText||'章纲');
        }else{
          showOutline(e.dataset.outline, e.textContent.trim());
        }
      });
    }
  }else if(mode==='assets'){
    // N1 资产可见化：让用户在界面看到系统手上有哪些资产
    const A=(window.M?M.state.assetsData:assetsData);
    if(!A){box.innerHTML='<div class="empty">加载中…</div>';}
    else{
      const kb=b=>b<1024?b+'B':(b/1024).toFixed(1)+'K';
      // 去重（用户指出）：总纲/卷纲/卷弧/细纲/章纲卡 已有专属 tab，资产页不再重复列出，
      // 只保留"没有专属入口"的资产 + 一行跳转提示。
      const OWNED=['总纲','卷纲','卷弧','细纲（逐章）','章纲卡（写手指令）'];
      const others=(A.assets||[]).filter(a=>!OWNED.includes(a.label));
      const ownedList=(A.assets||[]).filter(a=>OWNED.includes(a.label));
      // 马良式设定栏：搜索 + 加号(新建设定/新建角色/新建悬念) + 分类计数
      const nChar=(A.canon||[]).find(c=>/characters/.test(c.file||c.name||''))?.count||0;
      const nFs=(A.canon||[]).find(c=>/foreshadow/.test(c.file||c.name||''))?.count||0;
      let h='<div class="zg-tools"><input id="setSearch" placeholder="搜索设定…"><button class="zg-add" id="setAdd" title="添加设定">＋</button>'+
            '<div class="zg-addmenu" id="setAddMenu" style="display:none">'+
            '<div data-act="setting">新建设定</div><div data-act="role">新建角色</div><div data-act="suspense">新建悬念</div></div></div>';
      h+='<div class="set-counts"><span>设定 '+(others.length)+'</span><span>角色 '+nChar+'</span><span>悬念 '+nFs+'</span></div>';
      h+='<div class="gate-hint" style="padding:6px 8px 4px">这本书的资产（点击看全文）</div>';
      h+=others.map(a=>{
        const empty=a.count===0;
        return `<div class="item" data-asset="${esc(a.label)}" style="flex-direction:column;align-items:flex-start;gap:2px;${empty?'opacity:.5':''}">
          <span style="font-weight:600">${esc(a.label)}</span>
          <span style="font-size:11px;color:var(--ink-3)">${empty?'缺失':' '+a.count+' 个 · '+kb(a.bytes)+' · '+a.latest}</span>
        </div>`;
      }).join('');
      // 已归类资产只显示一行状态（不重复列文件）
      if(ownedList.length){
        h+='<div class="gate-hint" style="padding:12px 8px 4px">已归入专属 tab（仅状态）</div>';
        h+=ownedList.map(a=>`<div style="padding:3px 8px;font-size:11px;color:var(--ink-3)">${esc(a.label)} · ${a.count}个 · ${kb(a.bytes)} · ${a.latest}</div>`).join('');
      }
      h+='<div class="gate-hint" style="padding:12px 8px 4px">结构化真源（canon/）</div>';
      h+=(A.canon||[]).map(c=>{
        const cnt=(c.count!=null)?(' · '+c.count+'条'):'';
        return `<div class="item" data-canon="${esc(c.rel)}" style="flex-direction:column;align-items:flex-start;gap:2px">
          <span>${esc(c.name)}</span>
          <span style="font-size:11px;color:var(--ink-3)">${kb(c.bytes)}${cnt} · ${c.mtime}</span></div>`;
      }).join('');
      /* N2 待审区：agent 刚生成的草稿，人在此确认才落盘 */
      const drafts=A.drafts||[];
      h+='<div class="gate-hint" style="padding:12px 8px 4px">待审草稿（'+drafts.length+'）· 人确认才落盘</div>';
      h+=drafts.length
        ? drafts.map(d=>`<div class="item" data-draft="${esc(d.file)}" style="flex-direction:column;align-items:flex-start;gap:2px">
            <span style="font-weight:600">${esc(d.kind)}</span>
            <span style="font-size:11px;color:var(--ink-3)">${esc(d.file)} · ${d.bytes}B</span></div>`).join('')
        : '<div class="empty" style="padding:6px 8px">暂无待审草稿</div>';
      box.innerHTML=h;
      box.querySelectorAll('[data-asset]').forEach(e=>e.onclick=()=>M.fn.showAssetList(e.dataset.asset));
      box.querySelectorAll('[data-canon]').forEach(e=>e.onclick=()=>M.fn.showCanon(e.dataset.canon));
      box.querySelectorAll('[data-gen]').forEach(e=>e.onclick=()=>M.fn.genAssetDraft(e.dataset.gen));
      box.querySelectorAll('[data-draft]').forEach(e=>e.onclick=()=>M.fn.showDraft(e.dataset.draft));
    }
  }else if(mode==='tasks'){
    // 运行记录（地基第二块：长任务不再黑盒）
    const T=(window.M?M.state.tasksData:tasksData)||{stats:{},tasks:[]};
    const st=T.stats||{}; const bs=st.by_state||{};
    const badge=(s)=>{
      const m={running:['执行中','var(--warm)'],succeeded:['完成','var(--ink-3)'],
               failed:['失败','var(--danger)'],pending:['排队','var(--ink-3)'],
               paused:['已暂停','var(--warm)'],cancelled:['已取消','var(--ink-3)']}[s]||[s,'var(--ink-3)'];
      return `<span style="font-size:10px;color:${m[1]};border:1px solid ${m[1]};border-radius:3px;padding:0 4px">${m[0]}</span>`;
    };
    const fmtT=(t)=>{ if(!t)return ''; const d=new Date(t*1000);
      return `${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`; };
    let h='<div class="gate-hint" style="padding:8px 8px 6px">运行记录（内容归文件 · 状态归 DB）</div>';
    h+=`<div style="padding:0 8px 8px;font-size:11px;color:var(--ink-3)">共 ${st.total||0} 个任务`;
    if(st.running)h+=` · 执行中 ${st.running}`;
    if(st.failed)h+=` · 失败 <span style="color:var(--danger)">${st.failed}</span>`;
    h+='</div>';
    h+=`<div style="display:flex;gap:4px;padding:0 8px 8px;flex-wrap:wrap">
      <span class="tb" data-tfilter="" style="font-size:11px;padding:2px 6px;cursor:pointer;border-radius:3px;background:var(--line-soft)">全部</span>
      <span class="tb" data-tfilter="running" style="font-size:11px;padding:2px 6px;cursor:pointer">执行中</span>
      <span class="tb" data-tfilter="failed" style="font-size:11px;padding:2px 6px;cursor:pointer">失败</span>
      <span class="tb" data-tfilter="succeeded" style="font-size:11px;padding:2px 6px;cursor:pointer">完成</span>
    </div>`;
    const list=(T.tasks||[]);
    h+=list.length?list.map(t=>{
      const pct=Math.round((t.progress||0)*100);
      return `<div class="item" data-task="${esc(t.id)}" style="flex-direction:column;align-items:flex-start;gap:3px">
        <div style="display:flex;gap:6px;align-items:center;width:100%">
          <span style="font-weight:600;font-size:12px">${esc(t.title||t.kind)}</span>
          ${badge(t.state)}
          <span style="font-size:10px;color:var(--ink-3);margin-left:auto">${fmtT(t.updated_at)}</span>
        </div>
        <div style="font-size:11px;color:var(--ink-3)">${esc(t.book||'')}${t.chapter?' 第'+t.chapter+'章':''}${t.step?' · '+esc(t.step):''}</div>
        ${t.state==='running'?`<div style="width:100%;height:3px;background:var(--line-soft);border-radius:2px"><div style="width:${pct}%;height:100%;background:var(--warm);border-radius:2px"></div></div>`:''}
      </div>`;
    }).join(''):'<div class="empty" style="padding:8px">还没有运行记录。用「资产」tab 的 AI 生成试试。</div>';
    box.innerHTML=h;
    box.querySelectorAll('[data-tfilter]').forEach(e=>e.onclick=()=>{
      M.state.tasksFilter=e.dataset.tfilter; M.fn.loadTasks().then(()=>renderLeft());
    });
    box.querySelectorAll('[data-task]').forEach(e=>e.onclick=()=>M.fn.showTaskDetail(e.dataset.task));
  }else if(mode==='memory'){
    const items=(memoryData?.memory?.items)||[];
    box.innerHTML='<div class="gate-hint" style="padding-left:4px">全书记忆｜改后成为生成的权威上下文</div>'+
      '<div style="padding:8px 4px;"><button class="btn ghost" id="btnAddMem" style="width:100%">＋ 添加记忆</button></div>'+
      (items.length?items.map((m,i)=>`<div class="archive-card" data-mem="${i}">
        <div style="display:flex;gap:4px;align-items:center"><span class="badge">第${m.chapter||'?'}章</span>
          <span style="flex:1;font-weight:600">${esc(m.title||'未命名')}</span>
          <button class="gc-keep" data-med="${i}">改</button><button class="gc-keep" data-medel="${i}">删</button></div>
        <div class="kv">${esc(m.content||'')}</div></div>`).join(''):'<div class="empty">暂无记忆条目，点上面添加</div>');
    document.getElementById('btnAddMem').onclick=()=>addMemory(-1);
    box.querySelectorAll('[data-med]').forEach(e=>e.onclick=()=>addMemory(+e.dataset.med));
    box.querySelectorAll('[data-medel]').forEach(e=>e.onclick=async()=>{
      const idx=+e.dataset.medel;
      if(!confirm('删除这条记忆？'))return;
      const arr=[...(memoryData?.memory?.items||[])];arr.splice(idx,1);
      const r=await post('/api/memory/'+encodeURIComponent(curBook),{items:arr});
      if(r.ok){memoryData=await get('/api/memory/'+encodeURIComponent(curBook));renderLeft();}
    });
  }else if(mode==='archive' && archive){
    const btn=`<div style="padding:8px 4px 12px;display:flex;gap:6px;">
      <button class="btn ghost" id="btnFillCard" style="flex:1">＋ AI 补全角色卡</button>
      <button class="btn ghost" id="btnNewChar" style="flex:1">＋ 新建角色</button></div>`;
    // 内容关键词做成可点击定位（取每个短句的前12字做锚，避免整句太长匹配不到）
    const loc=(s)=>`<span class="kv" data-locate="${esc(s.slice(0,12))}" title="点击在正文定位" style="cursor:pointer;border-bottom:1px dashed var(--line)">${esc(s)}</span>`;
    const listItems=(arr)=>(arr||[]).length?arr.map(loc).join(''):'<div class="kv">—</div>';
    const jump=(ch,label)=>ch?`<span class="jump" data-jump="${ch}">${label||('第'+ch+'章')}</span>`:'';
    // Q1 修复（2026-11-30）：章号是"状态截至第N章"，不是"角色出场章"。
    // 若该章 > 当前章，说明这份状态来自"未来"（legacy 未核对），基线不可信——显式告警。
    const chars=archive.characters.map(c=>{
      const ch=c.chapter;
      const future=ch&&curCh&&ch>curCh;
      const chLabel=ch?(future?`状态截至第${ch}章 · ⚠晚于当前第${curCh}章（基线不可信）`:`状态截至第${ch}章`):'状态章未知';
      return `<div class="archive-card"><h4>${esc(c.name)} <span class="badge" ${future?'style="color:var(--danger)"':''}>${esc(chLabel)}</span>${jump(ch,'跳正文')}
        <button class="gc-keep" data-edit-char="${esc(c.name)}" style="float:right;padding:1px 7px;font-size:11px">编辑设定</button></h4>
       ${future?'<div style="color:var(--danger);font-size:11px;margin-top:2px">此状态记在后续章，当前写作不可当作已发生事实；需核对转正</div>':''}
       <div style="color:var(--ink-2);font-size:11px">已知：</div>${listItems(c.knows)}
       <div style="color:var(--ink-2);font-size:11px;margin-top:4px">未知：</div>${listItems(c.unknown)}
       <div style="color:var(--ink-2);font-size:11px;margin-top:4px">隐藏：</div>${listItems(c.hiding)}</div>`;
    }).join('');
    const TYPE_LABEL={identity_secret:'身份秘密',through_object:'贯穿物',single_beat:'单点高光'};
    const fores=archive.foreshadow.map(f=>{
      const noRecover=f.type==='through_object';
      return `<div class="archive-card"><h4>${esc(f.id)} <span class="tag">${esc(TYPE_LABEL[f.type]||f.type||'—')}</span>${jump(f.planted)}</h4>
       ${loc(f.content)}
       <div class="kv"><span class="tag">${esc(f.status||'—')}</span>${f.wiki_state?'<span class="tag">AI:'+esc(f.wiki_state)+'</span>':''}
         <span class="tag">埋第${f.planted||'?'}章</span>${noRecover?'<span class="tag">不催回收</span>':(f.recover?`<span class="tag">拟收第${f.recover}章</span>`:'')}</div>
       ${f.reader_known?`<div class="kv"><b>读者已知：</b>${esc(f.reader_known)}</div>`:''}
       ${f.author_answer?`<div class="kv"><b>作者答案：</b>${esc(f.author_answer)}</div>`:''}
       ${f.recover_mode?`<div class="kv" style="color:var(--ink-2)">回收方式：${esc(f.recover_mode)}</div>`:''}</div>`;
    }).join('');
    const tl=archive.timeline.map(t=>
      `<div class="archive-card"><h4>第${t.ch}章 <span class="badge">${esc(t.date)}</span>${jump(t.ch,'正文')}</h4>${loc(t.summary)}</div>`).join('');
    const doss=(archive.dossiers||[]).map(d=>
      `<div class="item" data-dossier="${d.ch}"><span>${esc(d.file)}</span><span class="badge">事实账</span></div>`).join('');
    box.innerHTML=btn+'<div class="gate-hint" style="padding-left:4px">点虚线短语定位正文｜点「正文」跳到该章</div><div class="sect">人物状态</div>'+chars+
      '<div class="sect">伏笔（三模型·三态）</div>'+fores+
      '<div class="sect">按章事实账</div>'+(doss||'<div class="empty">暂无档案</div>')+
      '<div class="sect">时间线</div>'+tl;
    const fb=document.getElementById('btnFillCard');
    if(fb)fb.onclick=openFillCard;
    const nc=document.getElementById('btnNewChar');
    if(nc)nc.onclick=newCharacter;
    box.querySelectorAll('[data-locate]').forEach(e=>e.onclick=()=>locateInText(e.dataset.locate));
    box.querySelectorAll('[data-edit-char]').forEach(e=>e.onclick=()=>openCharEditor(e.dataset.editChar));
    box.querySelectorAll('[data-jump]').forEach(e=>e.onclick=async()=>{
      await openCh(+e.dataset.jump);   // 跳到那章并加载正文
      mode='chapters';syncTabs();renderLeft(); // 切回章节 tab，让正文上下文可见
    });
    box.querySelectorAll('[data-dossier]').forEach(e=>e.onclick=async()=>{
      const ch=e.dataset.dossier;
      const d=await get(`/api/dossier/${encodeURIComponent(curBook)}/${ch}`);
      if(!d.ok){alert(d.error||'无档案');return;}
      const v=document.getElementById('outlineView');
      document.getElementById('outlineTitle').textContent=`第${ch}章｜事实账`;
      document.getElementById('outlineBody').textContent=d.text;
      v.style.display='flex';document.getElementById('tipbar').style.display='none';
      document.getElementById('editorWrap').style.display='none';
    });
  }else if(mode==='suspense' && suspense){
    // Q2 修复（2026-11-30）：后端 foreshadow_timeline.build() 已按 state 分组+排序
    // （alerts超期/nearing接近/待回收/贯穿物/已回收），旧前端把 counts+rows 全平铺。
    // 现在按状态分组、每组可折叠，默认展开"超期/接近/待回收"（最需处理的），
    // 贯穿物/已回收默认折叠。
    const c=suspense.counts||{};
    const GROUP_ORDER=['超过建议时间','接近建议时间','待回收','未埋','贯穿物（不要求回收）','已回收'];
    const DEFAULT_OPEN=new Set(['超过建议时间','接近建议时间','待回收']);
    const rowsBy={};
    (suspense.rows||[]).forEach(r=>{(rowsBy[r.state]=rowsBy[r.state]||[]).push(r);});
    const addBtn='<div style="padding:8px 4px 12px;"><button class="btn ghost" id="btnAddSuspense" style="width:100%">＋ 新建悬念</button></div>';
    const head='<div class="sect">四色预警（当前第'+(suspense.at_chapter||1)+'章）</div>'+
      Object.entries(c).map(([k,v])=>`<div class="item"><span style="color:${(suspense.rows.find(r=>r.state===k)||{}).color||'var(--ink-2)'}">${esc(k)}</span><span class="badge">${v}</span></div>`).join('');
    const cardOf=r=>`<div class="archive-card">
      <h4><span style="color:${r.color}">${esc(r.state)}</span> <span class="badge">${esc(r.id)}</span>
        <button class="gc-keep" data-fsstatus="${esc(r.id)}" style="float:right;padding:1px 7px;font-size:11px">改状态</button></h4>
      <div class="kv">${esc(r.content)}</div>
      <div class="kv">埋于第${r.planted}章，建议回收第${r.recover||'待定'}章${r.distance!==null?`（${r.distance>0?'还剩':'已超'}${Math.abs(r.distance)}章）`:''}</div>
      ${r.info_gap&&r.info_gap.missing?'<div class="kv" style="color:var(--mark)">缺：读者已知/作者答案标注</div>':''}
    </div>`;
    const groups=GROUP_ORDER.filter(g=>rowsBy[g]&&rowsBy[g].length).map(g=>{
      const open=DEFAULT_OPEN.has(g);
      const col=(rowsBy[g][0]||{}).color||'var(--ink-2)';
      return `<div class="fs-group" data-group="${esc(g)}">
        <div class="fs-group-hd" style="color:${col}"><span class="fs-caret">${open?'▾':'▸'}</span> ${esc(g)} <span class="badge">${rowsBy[g].length}</span></div>
        <div class="fs-group-body" style="display:${open?'block':'none'}">${rowsBy[g].map(cardOf).join('')}</div>
      </div>`;
    }).join('');
    box.innerHTML=addBtn+head+groups;
    document.getElementById('btnAddSuspense').onclick=addSuspense;
    box.querySelectorAll('.fs-group-hd').forEach(h=>h.onclick=()=>{
      const g=h.parentElement, body=g.querySelector('.fs-group-body');
      const open=body.style.display!=='none';
      body.style.display=open?'none':'block';
      const caret=h.querySelector('.fs-caret');
      if(caret)caret.textContent=open?'▸':'▾';
    });
    box.querySelectorAll('[data-fsstatus]').forEach(e=>e.onclick=()=>setFsStatus(e.dataset.fsstatus));
  }
}