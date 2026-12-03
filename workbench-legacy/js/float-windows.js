/* 墨案 · 浮窗与弹窗（可拖动浮窗 / 设定卡 / 工具箱 / 创建小说）
 *
 * 从 index.html 抽出（2026-11-30，M3 拆文件）。
 * 依赖：全局 curBook / archive / esc / get / post / openFloat / switchBook / init / toastLocate
 */

/* ===== 可拖动浮窗（照马良 creative-workflow 的 oe 组件逻辑） =====
   mousedown 抓偏移 → mousemove 用 rAF 更新 left/top → mouseup 松手；
   最小化只切宽度；关闭隐藏。拖动起点跳过按钮，避免误触。 */
const fc=document.getElementById('floatCard');
let fcDrag=null;
document.getElementById('fcHd').addEventListener('mousedown',e=>{
  if(e.target.closest('button'))return;
  const r=fc.getBoundingClientRect();
  fcDrag={dx:e.clientX-r.left,dy:e.clientY-r.top};
  fc.style.willChange='left,top';
  e.preventDefault();
});
document.addEventListener('mousemove',e=>{
  if(!fcDrag)return;
  if(fcDrag.raf)cancelAnimationFrame(fcDrag.raf);
  fcDrag.raf=requestAnimationFrame(()=>{
    const left=Math.max(0,Math.min(window.innerWidth-fc.offsetWidth,e.clientX-fcDrag.dx));
    const top=Math.max(0,Math.min(window.innerHeight-42,e.clientY-fcDrag.dy));
    fc.style.left=left+'px';fc.style.top=top+'px';fc.style.right='auto';fc.style.bottom='auto';
  });
});
document.addEventListener('mouseup',()=>{
  if(!fcDrag)return;
  if(fcDrag.raf)cancelAnimationFrame(fcDrag.raf);
  fcDrag=null;fc.style.willChange='auto';
});
let fcMin=false;
document.getElementById('fcMin').onclick=()=>{fcMin=!fcMin;fc.classList.toggle('min',fcMin);};
document.getElementById('fcClose').onclick=()=>{fc.classList.remove('show');};
function openFloat(title,tabs,renderBody,startTab){
  document.getElementById('fcTitle').textContent=title;
  const tabsEl=document.getElementById('fcTabs');
  tabsEl.innerHTML=tabs.map((t,i)=>`<span class="ft ${i===(startTab||0)?'on':''}" data-i="${i}">${esc(t)}</span>`).join('');
  tabsEl.querySelectorAll('.ft').forEach(el=>el.onclick=()=>{
    tabsEl.querySelectorAll('.ft').forEach(x=>x.classList.remove('on'));
    el.classList.add('on');renderBody(+el.dataset.i);
  });
  fcMin=false;fc.classList.remove('min');
  renderBody(startTab||0);
  if(!fc.classList.contains('show')){
    const w=window.innerWidth,h=window.innerHeight;
    fc.style.left=Math.min(w-360,180)+'px';fc.style.top=Math.min(h-420,120)+'px';
    fc.classList.add('show');
  }
}
/* 设定卡浮窗：人物状态 / 伏笔 / 时间线（复用已加载的 archive） */
document.getElementById('btnCard').onclick=async()=>{
  if(!archive)archive=await get('/api/archive/'+encodeURIComponent(curBook));
  openFloat('设定卡｜'+curBook,['人物状态','伏笔','时间线'],i=>{
    const body=document.getElementById('fcBody');
    if(i===0){
      body.innerHTML=(archive.characters||[]).length?archive.characters.map(c=>
        `<div class="archive-card"><h4>${esc(c.name)} <span class="badge">第${c.chapter||'?'}章</span></h4>
         <div class="kv"><b>已知：</b>${esc(c.knows.join('；')||'—')}</div>
         <div class="kv"><b>未知：</b>${esc(c.unknown.join('；')||'—')}</div>
         <div class="kv"><b>隐藏：</b>${esc(c.hiding.join('；')||'—')}</div></div>`).join(''):'<div class="empty">暂无人物档案（跑闸门后生成）</div>';
    }else if(i===1){
      body.innerHTML=(archive.foreshadow||[]).length?archive.foreshadow.map(f=>
        `<div class="archive-card"><h4>${esc(f.id)} <span class="badge">${esc(f.type)}</span></h4>
         <div class="kv">${esc(f.content)}</div><div class="kv"><span class="tag">${esc(f.status)}</span></div></div>`).join(''):'<div class="empty">暂无伏笔</div>';
    }else{
      body.innerHTML=(archive.timeline||[]).length?archive.timeline.map(t=>
        `<div class="archive-card"><h4>第${t.ch}章 <span class="badge">${esc(t.date)}</span></h4><div class="kv">${esc(t.summary)}</div></div>`).join(''):'<div class="empty">暂无时间线</div>';
    }
  });
};
/* 创作工具箱浮窗：把常用操作集中，点击执行对应功能 */
document.getElementById('btnToolbox').onclick=()=>{
  const tools=[
    ['跑闸门','确定性问题：重复/声纹/座次/字数','btnGate'],
    ['文风检查','真人基准带 + 超标倍数','btnStyle'],
    ['AI 审稿','分三类/附原句/正文高亮','btnReview'],
    ['悬念预警','四色预警 + 伏笔回收','tabSuspense'],
  ];
  openFloat('创作工具箱',['常用'],()=>{
    document.getElementById('fcBody').innerHTML=tools.map(([n,d,id])=>
      `<div class="archive-card" style="cursor:pointer" data-tool="${id}">
        <h4>${esc(n)}</h4><div class="kv">${esc(d)}</div></div>`).join('')+
      '<div class="kv" style="margin-top:10px;color:var(--ink-2)">提示：选中正文段落可直接重写</div>';
    document.querySelectorAll('#fcBody [data-tool]').forEach(el=>el.onclick=()=>{
      document.getElementById(el.dataset.tool).click();
      if(el.dataset.tool==='tabSuspense'){ /* 左栏切悬念 */ }
    });
  });
};

/* 创建小说弹窗（仿马良） */
const mask=document.getElementById('createMask');
document.getElementById('btnNew').onclick=()=>{mask.classList.add('show');};
document.getElementById('btnCancelNew').onclick=()=>{mask.classList.remove('show');};
/* 生成书名/简介（辅助）：出候选，点候选填入主输入框，不替用户定 */
document.getElementById('btnGenTitle').onclick=async()=>{
  const brief=document.getElementById('titleBrief').value.trim();
  const genre=[...document.querySelectorAll('#genres .chip.on')].map(c=>c.dataset.g).join('、');
  const box=document.getElementById('titleCands');
  if(!brief){box.innerHTML='<span style="color:var(--ink-2)">先写几句书名气质/关键词</span>';return;}
  box.innerHTML='<span class="spin"></span> 生成中…';
  const r=await post('/api/gen_title',{brief,genre});
  if(!r.ok){box.textContent='失败：'+(r.error||'未知');return;}
  const lines=r.text.split('\n').map(x=>x.replace(/^\s*\d+[.、)]\s*/,'').trim()).filter(x=>x&&x.length<=30);
  box.innerHTML=lines.length?lines.map(t=>`<div class="cand-title" data-title="${esc(t)}" style="cursor:pointer;padding:2px 6px;border-radius:6px;color:var(--accent)">${esc(t)}</div>`).join(''):`<pre style="white-space:pre-wrap">${esc(r.text)}</pre>`;
  box.querySelectorAll('.cand-title').forEach(el=>el.onclick=()=>{
    document.getElementById('newTitle').value=el.dataset.title;
    box.querySelectorAll('.cand-title').forEach(x=>x.style.background='');
    el.style.background='var(--accent-soft)';toastLocate('已填入书名：'+el.dataset.title);
  });
};
document.getElementById('btnGenIntro').onclick=async()=>{
  const brief=document.getElementById('introBrief').value.trim();
  const genre=[...document.querySelectorAll('#genres .chip.on')].map(c=>c.dataset.g).join('、');
  const box=document.getElementById('introCand');
  if(!brief){box.innerHTML='<span style="color:var(--ink-2)">先写主角身份/困境/金手指等设定</span>';return;}
  box.innerHTML='<span class="spin"></span> 生成中…';
  const r=await post('/api/gen_intro',{brief,genre});
  if(!r.ok){box.textContent='失败：'+(r.error||'未知');return;}
  box.innerHTML=`<div style="white-space:pre-wrap;color:var(--ink)">${esc(r.text)}</div>
    <button class="btn" id="btnAdoptIntro" style="margin-top:8px;padding:4px 12px;font-size:11px">采用这段简介</button>`;
  document.getElementById('btnAdoptIntro').onclick=()=>{
    document.getElementById('newDesc').value=r.text.trim();toastLocate('已填入简介');
  };
};
const genreList=['玄幻','仙侠','都市','末世','古言','科幻','悬疑','历史','武侠'];
document.getElementById('genres').innerHTML=genreList.map((g,i)=>`<span class="chip ${i===8?'on':''}" data-g="${g}">${g}</span>`).join('');
document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>c.classList.toggle('on'));
document.getElementById('btnCreateNovel').onclick=async()=>{
  const title=document.getElementById('newTitle').value.trim();
  if(!title){alert('请填写小说标题');return;}
  const genres=[...document.querySelectorAll('.chip.on')].map(c=>c.dataset.g);
  const desc=document.getElementById('newDesc').value.trim();
  const r=await post('/api/book/create',{title,genres,desc});
  if(r.ok){
    alert('已创建《'+r.book+'》');
    mask.classList.remove('show');
    // 刷新书目并切到新书（统一走 switchBook，重置所有缓存）
    allBooks=(await get('/api/books')).books||[];
    await switchBook(r.book);
  }else{
    alert('创建失败：'+(r.error||'未知'));
  }
};
