/* 墨案 · 主应用逻辑（从 index.html 抽出，2026-11-30）
 *
 * 依赖：js/store.js（M 命名空间）、js/ui-shell.js（toast/esc）
 * 顺序：store → ui-shell → assets → float-windows → app
 */

const API='';
let curBook='我在南梁写死法',curCh=null,mode='chapters',chapters=[],archive=null,suspense=null;
let allBooks=[];
let selRange=null,pendingRewrite=null,curMd5='',curTarget='work';
let outlineMode='',outlines=null,outlineCache={},memoryData=null,assetsData=null,gateStatus=null;
let tasksData=null;  // tasksFilter 改用 M.state.tasksFilter

/* 把主 script 的局部状态同步到 M.state（跨文件模块从这里读）
 * 拆分后各模块（js/assets.js 等）通过 M.state 访问共享状态，
 * 所以关键赋值后要调一次 syncState()。 */
function syncState(){
  if(!window.M)return;
  const S=window.M.state;
  S.curBook=curBook; S.curCh=curCh; S.mode=mode;
  S.chapters=chapters; S.archive=archive; S.suspense=suspense;
  S.outlines=outlines; S.outlineCache=outlineCache;
  S.memoryData=memoryData;
  // assetsData / tasksData 由 js/assets.js 写入，这里不覆盖（否则会把新数据冲掉）
  S.gateStatus=gateStatus;
}

/* 技巧提示条：关闭后记住 */
if(localStorage.getItem('moan-tipclosed')==='1'){
  const tb=document.getElementById('tipbar');if(tb)tb.style.display='none';
}
document.getElementById('tipClose').onclick=()=>{
  document.getElementById('tipbar').style.display='none';
  localStorage.setItem('moan-tipclosed','1');
};
/* 章节搜索框：仅在章节 tab 显示，输入即过滤 */
document.getElementById('chapterSearch').addEventListener('input',e=>{
  if(mode==='chapters')renderLeft();
});

async function get(u){return (await fetch(API+u)).json();}
async function post(u,b){return (await fetch(API+u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})})).json();}
/* toast / esc / 明暗 / 横格线 → 已抽到 /js/ui-shell.js */

/* 左栏面板（右键菜单/章节列表/大纲/资产/运行/记忆/档案/悬念）→ 已抽到 /js/left-panel.js */

/* 新建悬念 / 升态确认（O3 自我迭代第2个点）：机器不自动改伏笔，全靠人确认 */
async function addSuspense(){
  const content=prompt('悬念内容（一句话：埋什么、会怎么揭示）');
  if(!content||!content.trim())return;
  const type=prompt('类型：identity_secret(身份秘密) / through_object(贯穿物) / single_beat(单点高光)','identity_secret');
  if(!type)return;
  const planted=prompt('埋在第几章',String(curCh||1));
  const readerKnown=prompt('读者已知（留空日后补）','');
  const authorAnswer=prompt('作者答案（留空日后补）','');
  const r=await post(`/api/foreshadow/${encodeURIComponent(curBook)}/write`,
    {op:'add',content:content.trim(),type,planted: parseInt(planted)||curCh||1,
     reader_known:readerKnown||'',author_answer:authorAnswer||''});
  if(r.ok){suspense=await get('/api/foreshadow/'+encodeURIComponent(curBook)+'?at='+(curCh||1));
    renderLeft();alert('已新建 '+r.id+'（已落盘 foreshadow.json）');}
  else alert('新建失败：'+(r.error||'未知'));
}
async function setFsStatus(fsid){
  const newStatus=prompt(`将 ${fsid} 改为什么状态？\n可选：已规划 / 已埋 / 已回收 / 已作废\n（贯穿物不要求回收）`,'已埋');
  if(!newStatus)return;
  const evidence=prompt('升态依据（正文第几章/哪句，可留空，留空记为"人确认"）','');
  const r=await post(`/api/foreshadow/${encodeURIComponent(curBook)}/write`,
    {op:'status',id:fsid,status:newStatus.trim(),evidence:evidence||''});
  if(r.ok){suspense=await get('/api/foreshadow/'+encodeURIComponent(curBook)+'?at='+(curCh||1));
    renderLeft();toastLocate(`${fsid}: ${r.from}→${r.to} 已落盘`);}
  else alert('升态失败：'+(r.error||'未知'));
}
/* 引用卡定位：点档案卡里的关键短语 → 在正文找到它、滚过去、 hlLayer 高亮闪一下。
   借鉴马良"点引用卡定位到正文对应位置"。textarea 不能局部高亮，复用已有 hlLayer。 */
let locTimer=null;
function locateInText(keyword){
  let kw=String(keyword||'').trim();
  if(kw.length<2)return;
  const txt=document.getElementById('editor').value||'';
  let pos=txt.indexOf(kw),hit=kw;
  if(pos<0){
    // 档案卡是概括语，和正文措辞不同：用 2~6 字滑动窗口取候选，长的优先（更精确）
    const clean=kw.replace(/[『』「」『』，。、；：——…《》\s]/g,'');
    const cands=new Set();
    for(let n=6;n>=2;n--)for(let i=0;i+n<=clean.length;i++)cands.add(clean.slice(i,i+n));
    // 也保留原来的专名（含标点分隔的完整词）
    for(const w of kw.split(/[『』「」，。、；：\s]+/).filter(x=>x.length>=2))cands.add(w);
    const sorted=[...cands].sort((a,b)=>b.length-a.length);
    for(const c of sorted){const p=txt.indexOf(c);if(p>=0){pos=p;hit=c;break;}}
  }
  if(pos<0){toastLocate('正文里没找到匹配词（「'+kw.slice(0,16)+'」）');return;}
  kw=hit; // 用实际命中的片段高亮，不用整句
  // 用 hlLayer 显示定位高亮（复用审稿高亮层，但独立一次性的）
  const layer=document.getElementById('hlLayer');
  layer.classList.remove('single');
  layer.innerHTML='';
  const frag=document.createDocumentFragment();
  frag.appendChild(document.createTextNode(txt.slice(0,pos).replace(/[^\n]/g,'\u00a0')));
  const m=document.createElement('mark');m.className='c1';m.textContent=txt.slice(pos,pos+kw.length);
  frag.appendChild(m);
  frag.appendChild(document.createTextNode(txt.slice(pos+kw.length).replace(/[^\n]/g,'\u00a0')));
  layer.appendChild(frag);
  // 滚动到该处：按换行数估算像素（行高约 36.55px = 17px*2.15）
  const before=txt.slice(0,pos);
  const lines=before.split('\n').length-1;
  const wrap=document.getElementById('editorWrap');
  wrap.scrollTop=Math.max(0,lines*36.55-wrap.clientHeight/2);
  setTimeout(()=>{layer.innerHTML='';},2200);
  toastLocate('定位到正文：'+kw.slice(0,16));
}
function toastLocate(msg){
  let t=document.getElementById('locToast');
  if(!t){t=document.createElement('div');t.id='locToast';
    t.style.cssText='position:fixed;bottom:40px;left:50%;transform:translateX(-50%);z-index:999;background:var(--ink);color:var(--paper);padding:8px 16px;border-radius:8px;font-size:12px;box-shadow:var(--shadow);';
    document.body.appendChild(t);}
  t.textContent=msg;t.style.display='block';
  clearTimeout(locTimer);locTimer=setTimeout(()=>{t.style.display='none';},1800);
}
/* O17 保存状态三态统一入口：saving(保存中/转圈) / saved(已保存) / unsaved(未保存)
   借鉴笔灵 saving/save_success/save_error，本地微点不弹 toast。label 可选，缺省按态给默认文案。 */
function setSaveState(state,label){
  const se=document.getElementById('saveStatus');if(!se)return;
  se.classList.remove('s-saving','s-saved','s-unsaved');
  se.classList.add('s-'+state);
  const txt=document.getElementById('saveStatusText');
  if(txt)txt.textContent=label||({saving:'保存中…',saved:'已保存',unsaved:'未保存'}[state]||'');
  se.style.color=state==='unsaved'?'var(--danger)':'';
}
/* 统一更新顶部面包屑 + 底部状态栏（布局重构后集中管理） */
function updateStatus({chapter,file,md5,bytes,saved}={}){
  const set=(id,v)=>{const e=document.getElementById(id);if(e)e.textContent=v;};
  if(chapter){
    set('crumb',`${curBook} / 第 ${chapter} 章`);
    set('chapterStatus',`第 ${chapter} 章｜${file||''}`);
    // 正文头：大号章号 + 章名（对标马良）
    set('chHeadNo',String(chapter).padStart(2,'0'));
    const _ct=(chapters||[]).find(c=>c.n===chapter);
    set('chHeadTitle',(_ct&&(_ct.title||_ct.name))||`第 ${chapter} 章`);
  }else{
    set('crumb','写作｜校订｜一致性');
    set('chapterStatus','未选择章节');
    set('chHeadNo','--');
    set('chHeadTitle','未选择章节');
  }
  const txt=document.getElementById('editor')?.value||'';
  const han=(txt.match(/[\u4e00-\u9fff]/g)||[]).length;
  set('wordStatus',`${han} 字`);
  set('topWords',`${han.toLocaleString()}字`);
  if(md5)set('md5Status',`md5 ${md5.slice(0,12)}`);
  if(saved!==undefined){setSaveState(saved?'saved':'unsaved');}
  if(bytes)set('md5Status',`md5 ${(md5||'').slice(0,12)}｜${bytes}B`);
  // N3：全书诊断聚合（几章通过/不可放行/未检测）
  try{
    const gs=gateStatus||{};
    const ns=chapters.map(c=>c.n);
    let ok=0,p1c=0,p2c=0,none=0;
    ns.forEach(n=>{
      const g=gs[n];
      if(!g){none++;return;}
      if((g.p0||0)>0||(g.p1||0)>0)p1c++;
      else if((g.p2||0)>0)p2c++;
      else ok++;
    });
    const d=document.getElementById('diagStatus');
    if(d){
      d.textContent=`诊断 ${ok}通过 ${p1c}不可放行 ${p2c}轻微 ${none}未检`;
      d.style.color=p1c?'var(--danger)':(p2c?'var(--warm)':'var(--ink-3)');
      d.onclick=()=>{
        alert('全书闸门诊断\n\n'+
          ns.map(n=>{const g=gs[n];return g?`第${n}章 P0=${g.p0||0} P1=${g.p1||0} P2=${g.p2||0}｜${g.verdict||''}｜${g.when}`:`第${n}章 未检测`;}).join('\n'));
      };
    }
  }catch(e){}
}
async function openCh(n){
  curCh=n;
  const d=await get(`/api/chapter/${encodeURIComponent(curBook)}/${n}`);
  document.getElementById('editor').value=d.text||'';
  autoGrow();
  // 切章清空审稿高亮，避免旧章高亮错位
  reviewItems=[];reviewSel.clear();reviewAll=false;
  document.getElementById('hlLayer').innerHTML='';
  document.getElementById('reviewFilter').innerHTML='';
  document.getElementById('editorWrap').scrollTop=0;
  curMd5=d.md5||'';curTarget='work';
  updateStatus({chapter:n,file:d.file,md5:d.md5,saved:true});renderLeft();
  // 查歧义文件：_新稿.md 等，黄条提示（不自动合并）
  const rv=await get(`/api/chapter/${encodeURIComponent(curBook)}/${n}/resolve`);
  const amb=document.getElementById('ambiguityBar');
  if(rv.warning){amb.style.display='block';amb.textContent=rv.warning;}
  else amb.style.display='none';
  loadGuard(n);
  loadVersions();
}
/* 数据地基告警（O7）：把 memory_guard 的 legacy 缺口接进 UI，防"假闭环" */
let guardCache=null;
async function loadGuard(n){
  const bar=document.getElementById('guardBar'),detail=document.getElementById('guardDetail');
  detail.style.display='none';
  try{
    const r=await get(`/api/memory-guard/${encodeURIComponent(curBook)}/${n}`);
    guardCache=r;
    if(r.ok&&r.gaps&&r.gaps.length){
      bar.style.display='block';
      bar.textContent=`数据地基告警：本章有 ${r.gaps.length} 个角色的防矛盾基线是过期/缺失的（新章标了 legacy 未核对，代码拒绝当真）——点开看明细`;
      bar.onclick=()=>{
        const open=detail.style.display==='block';
        detail.style.display=open?'none':'block';
        if(!open)detail.textContent=r.gaps.map(g=>`• ${g.who}：${g.problem}（可信基线停在第${g.latest}章，跳过${g.skipped_legacy}条 legacy）`).join('\n')
          +'\n\n说明：这些人物上"防矛盾闭环"是名义上的，写他们时需人工核对。要补齐需把 legacy 条目逐条对照定稿核对转正（需人拍板）。';
      };
    }else bar.style.display='none';
  }catch(e){bar.style.display='none';}
}
/* 切换书籍（O1 自我迭代第1个优化点）：/api/books 已备，这里做下拉 + 缓存重置 + 记住选择 */
async function loadBookList(){
  allBooks=(await get('/api/books')).books||[];
  const saved=localStorage.getItem('moan-book');
  if(saved && allBooks.includes(saved))curBook=saved;
  else if(allBooks.length)curBook=allBooks[0];
  document.getElementById('curBookLabel').textContent=curBook;
  syncState();
}
function renderBookMenu(){
  const m=document.getElementById('bookMenu');
  m.innerHTML=allBooks.map(b=>`<div class="book-opt" data-book="${esc(b)}" style="padding:8px 12px;font-size:12px;cursor:pointer;border-radius:6px;${b===curBook?'background:var(--accent-soft);color:var(--accent);font-weight:600':''}">${esc(b)}</div>`).join('');
  m.querySelectorAll('[data-book]').forEach(el=>el.onclick=async()=>{
    m.style.display='none';
    const b=el.dataset.book;if(b===curBook)return;
    await switchBook(b);
  });
}
async function switchBook(book){
  curBook=book;localStorage.setItem('moan-book',book);syncState();
  document.getElementById('curBookLabel').textContent=book;
  // 重置所有书相关缓存，防串书
  curCh=null;chapters=[];archive=null;suspense=null;memoryData=null;outlines=null;outlineCache={};keepSet=new Set();
  document.getElementById('hlLayer').innerHTML='';
  document.getElementById('reviewFilter').innerHTML='';
  document.getElementById('issues').innerHTML='';
  closeOutline();mode='chapters';syncTabs();
  chapters=(await get('/api/book/'+encodeURIComponent(curBook)+'/chapters')).chapters||[];
  // N3：拉每章闸门状态（用于章节行完成度 + 状态栏诊断）
  try{
    const g=await get('/api/gate_status/'+encodeURIComponent(curBook));
    gateStatus={}; (g.chapters||[]).forEach(x=>gateStatus[x.n]=x);
  }catch(e){ gateStatus={}; }
  await loadWaivers();
  if(chapters.length)await openCh(chapters[0].n);
  renderLeft();
  toastLocate('已切换到《'+book+'》');
}
document.getElementById('btnBookPicker').onclick=(e)=>{e.stopPropagation();
  renderBookMenu();const m=document.getElementById('bookMenu');m.style.display=m.style.display==='block'?'none':'block';};
document.addEventListener('click',()=>{document.getElementById('bookMenu').style.display='none';});

async function init(){
  await loadBookList();
  chapters=(await get('/api/book/'+encodeURIComponent(curBook)+'/chapters')).chapters||[];
  // N3：拉每章闸门状态
  try{
    const g=await get('/api/gate_status/'+encodeURIComponent(curBook));
    gateStatus={}; (g.chapters||[]).forEach(x=>gateStatus[x.n]=x);
  }catch(e){ gateStatus={}; }
  await loadWaivers();
  if(chapters.length)await openCh(chapters[0].n);renderLeft();
  if(typeof syncNav==='function')syncNav();  // 首屏初始化 4-tab 导航
}
document.getElementById('tabChapters').onclick=()=>{mode='chapters';closeOutline();syncTabs();renderLeft();};
document.getElementById('tabArchive').onclick=async()=>{mode='archive';closeOutline();syncTabs();if(!archive)archive=await get('/api/archive/'+encodeURIComponent(curBook));renderLeft();};
document.getElementById('tabSuspense').onclick=async()=>{mode='suspense';closeOutline();syncTabs();
  const at=curCh||1;
  suspense=await get('/api/foreshadow/'+encodeURIComponent(curBook)+'?at='+at);renderLeft();};
document.getElementById('tabMemory').onclick=async()=>{mode='memory';closeOutline();syncTabs();
  memoryData=await get('/api/memory/'+encodeURIComponent(curBook));renderLeft();};
  document.getElementById('tabAssets').onclick=async()=>{mode='assets';closeOutline();syncTabs();await M.fn.loadAssets();syncState();renderLeft();};
document.getElementById('tabOutline').onclick=async()=>{mode='outline';outlineMode='volume';syncTabs();
  await loadOutlines();renderLeft();};
document.getElementById('tabChapterOutline').onclick=async()=>{mode='outline';outlineMode='chapter';syncTabs();
  await loadOutlines();renderLeft();};
/* 资产与运行记录 → 已抽到 /js/assets.js（M.fn.*） */
document.getElementById('tabTasks').onclick=async()=>{mode='tasks';syncTabs();await M.fn.loadTasks();renderLeft();};
/* ===== 4 主 tab + 二级 chips（信息架构收敛，纯 UI 包装，不改渲染逻辑） =====
   原 8 个 tab 隐藏但保留 DOM/id；新导航点 chip 时触发对应原 tab 的 click()。 */
const NAV_MAP={
  catalog:[{label:'章节',id:'tabChapters'}],
  zhanggang:[{label:'总纲',id:'tabOutline'},{label:'章纲',id:'tabChapterOutline'}],
  // 用户2026-11-30：审查组改为马良式「设定」——设定/角色/悬念三类（记忆暂留）
  review:[{label:'设定',id:'tabAssets'},{label:'角色',id:'tabArchive'},
          {label:'悬念',id:'tabSuspense'},{label:'记忆',id:'tabMemory'}],
  run:[{label:'运行',id:'tabTasks'}],
};
const MODE2NAV={chapters:'catalog',outline:'zhanggang',tasks:'run',
                assets:'review',archive:'review',memory:'review',suspense:'review'};
let curNav='catalog';
function renderSubChips(group){
  const box=document.getElementById('subChips');if(!box)return;
  box.innerHTML='';
  const items=NAV_MAP[group]||[];
  // 只有一个子项时整行隐藏（对齐马良：单行 tab，不出现同名重复 chip）
  const only=items.length===1;
  box.style.display=only?'none':'flex';
  if(only && items[0]){
    // 单子项：直接把它当作当前视图，不显示 chip
    const id=items[0].id;
    box.dataset.single=id;
  }else{
    delete box.dataset.single;
    items.forEach(it=>{
      const c=document.createElement('div');c.className='sc';c.textContent=it.label;c.dataset.legacy=it.id;
      c.onclick=()=>{const el=document.getElementById(it.id);if(el)el.click();};
      box.appendChild(c);
    });
  }
}
function syncNav(){
  const g=MODE2NAV[mode]||'catalog';curNav=g;
  document.querySelectorAll('#tabsNew .tn').forEach(t=>t.classList.toggle('on',t.dataset.group===g));
  renderSubChips(g);
  // 高亮当前 mode 对应的 chip
  const activeId=({chapters:'tabChapters',archive:'tabArchive',memory:'tabMemory',assets:'tabAssets',
                   tasks:'tabTasks',suspense:'tabSuspense',
                   outline:outlineMode==='chapter'?'tabChapterOutline':'tabOutline'})[mode];
  document.querySelectorAll('#subChips .sc').forEach(c=>c.classList.toggle('on',c.dataset.legacy===activeId));
}
document.querySelectorAll('#tabsNew .tn').forEach(t=>{
  t.onclick=()=>{
    const g=t.dataset.group;
    document.querySelectorAll('#tabsNew .tn').forEach(x=>x.classList.toggle('on',x===t));
    curNav=g;renderSubChips(g);
    const first=NAV_MAP[g]&&NAV_MAP[g][0];
    if(!first)return;
    // 只在当前视图不等于目标子项时才派发（单子项组直接进入，无需二次点击）
    const cur=({chapters:'tabChapters',archive:'tabArchive',memory:'tabMemory',assets:'tabAssets',
                tasks:'tabTasks',suspense:'tabSuspense',
                outline:outlineMode==='chapter'?'tabChapterOutline':'tabOutline'})[mode];
    if(cur!==first.id){const el=document.getElementById(first.id);if(el)el.click();}
  };
});
document.getElementById('btnCloseOutline').onclick=closeOutline;
function closeOutline(){const v=document.getElementById('outlineView');if(v)v.style.display='none';
  const t=document.getElementById('tipbar');if(t)t.style.display='';
  const w=document.getElementById('editorWrap');if(w)w.style.display='';}
async function loadOutlines(){
  if(!outlines){
    const r=await get('/api/outlines/'+encodeURIComponent(curBook));
    outlines=r.files||[];
    outlines.cards=r.cards||[];   // M2：章纲卡列表（马良式三级结构）
  }
}
async function addMemory(idx){
  const arr=[...((memoryData?.memory?.items)||[])];
  const cur=idx>=0?arr[idx]:{title:'',content:'',chapter:curCh||1};
  const title=prompt('记忆标题（如：沈砚的全知被点破）',cur.title||'');
  if(title===null)return;
  const content=prompt('记忆内容（这条事实后续不能重复/矛盾）',cur.content||'');
  if(content===null)return;
  const chapter=prompt('发生在第几章',String(cur.chapter||curCh||1));
  const item={title,content,chapter:parseInt(chapter)||1};
  if(idx>=0)arr[idx]=item;else arr.push(item);
  const r=await post('/api/memory/'+encodeURIComponent(curBook),{items:arr});
  if(r.ok){memoryData=await get('/api/memory/'+encodeURIComponent(curBook));renderLeft();toastLocate('记忆已落盘');}
  else alert('保存失败：'+(r.error||'未知'));
}
/* 新建角色（O2）：空编辑卡 → 填 → POST create（备份+审计+防重名） */
function newCharacter(){
  const name=prompt('新角色名（须唯一）');
  if(!name||!name.trim())return;
  window.__ceName='__NEW__:'+name.trim();
  document.getElementById('ceTitle').textContent='新建角色｜'+name.trim();
  document.getElementById('ceBody').innerHTML=
    '<div class="ce-fld"><label>角色名</label><input value="'+esc(name.trim())+'" disabled></div>'+
    `<div class="ce-fld"><label>声音 / 说话方式</label><textarea data-k="voice" placeholder="称谓、句长、禁用句式"></textarea></div>`+
    `<div class="ce-fld"><label>触发动作</label><textarea data-k="trigger" placeholder="遇到什么必做什么"></textarea></div>`+
    `<div class="ce-fld"><label>层级 tier</label><input data-k="tier" value="C"></div>`+
    `<div class="ce-fld"><label>跨度 span</label><input data-k="span" placeholder="如 1-50"></div>`+
    `<div class="ce-fld"><label>AI 可见性 wiki_state</label><input data-k="wiki_state" value="locked"><div class="ce-hint">locked=对AI隐藏（与 hiding 语义相反，改前确认）</div></div>`+
    '<div style="font-size:11px;color:var(--ink-2);margin:10px 0">static 深层设定（可留空，之后补）</div>'+
    `<div class="ce-fld"><label>核心欲望</label><textarea data-k="static.core_desire"></textarea></div>`+
    `<div class="ce-fld"><label>底线</label><textarea data-k="static.bottom_line"></textarea></div>`+
    `<div class="ce-fld"><label>决策模式</label><textarea data-k="static.decision_pattern"></textarea></div>`;
  const ed=document.getElementById('charEditor');ed.classList.add('show');
  ed.style.left=Math.max(10,(window.innerWidth-ed.offsetWidth)/2)+'px';
  ed.style.top=Math.max(10,(window.innerHeight-ed.offsetHeight)/2)+'px';
  document.getElementById('ceSaved').textContent='新角色，保存后写入 characters.json';
}
/* 设定编辑卡（O2）：档案 tab 角色卡「编辑」→ 读完整角色 → 结构化编辑 → 人保存才写回 */
async function openCharEditor(name){
  const d=await get('/api/character/'+encodeURIComponent(curBook)+'/'+encodeURIComponent(name));
  if(!d.ok){alert(d.error||'读取失败');return;}
  const c=d.character,st=c.static||{};
  const fld=(key,label,val,hint)=>`<div class="ce-fld"><label>${label}</label><textarea data-k="${key}">${esc(val||'')}</textarea>${hint?`<div class="ce-hint">${hint}</div>`:''}</div>`;
  document.getElementById('ceTitle').textContent=name+'｜设定编辑';
  document.getElementById('ceBody').innerHTML=
    '<div style="font-size:11px;color:var(--ink-2);margin-bottom:10px">顶层字段（角色声音/定位）</div>'+
    fld('voice','声音 / 说话方式',c.voice,'对上/私下的称谓、句长、禁用句式')+
    fld('trigger','触发动作','', '')+
    `<div class="ce-fld"><label>层级 tier</label><input data-k="tier" value="${esc(c.tier||'')}"></div>`+
    fld('span','跨度 span',c.span,'')+
    `<div class="ce-fld"><label>AI 可见性 wiki_state</label><input data-k="wiki_state" value="${esc(c.wiki_state||'')}"><div class="ce-hint">locked=对AI隐藏（旧字段；新开关见下方两个，语义已按马良口径区分）</div></div>`+
    /* C89（2026-11-30 用户拍板）：两个开关语义分开，不再混用 */
    `<div class="ce-fld" style="border-top:1px solid var(--line);padding-top:10px">
       <label style="display:flex;align-items:center;gap:8px;font-size:12px;color:var(--ink)">
         <input type="checkbox" data-k="hiddenFromAi" ${c.hiddenFromAi?'checked':''} style="width:auto">
         对 AI 隐藏（作者藏牌）
       </label>
       <div class="ce-hint">开启后该条目不装配进任何 AI 上下文。用于防剧透、防 AI 提前写漏。<b>和"角色藏心事"不是一回事</b>——角色藏的心事要喂给 AI，让 AI 写出他的隐瞒行为。</div>
     </div>`+
    `<div class="ce-fld">
       <label>按卷渐进开放 revealVolume</label>
       <input data-k="revealVolume" type="number" min="1" value="${esc(c.revealVolume||'')}" placeholder="留空=不限">
       <div class="ce-hint">填卷号后，只有正文进度到达该卷时才对 AI 可见。留空表示不限制。</div>
     </div>`+
    '<div style="font-size:11px;color:var(--ink-2);margin:14px 0 10px;border-top:1px solid var(--line);padding-top:10px">static 深层设定</div>'+
    fld('static.core_desire','核心欲望',st.core_desire,'')+
    fld('static.bottom_line','底线',st.bottom_line,'')+
    fld('static.decision_pattern','决策模式',st.decision_pattern,'')+
    fld('static.core_fear','核心恐惧',st.core_fear,'');
  // 回填 trigger（顶层textarea，key带前缀识别）
  const trg=document.querySelector('#ceBody [data-k="trigger"]');if(trg)trg.value=c.trigger||'';
  const ed=document.getElementById('charEditor');ed.classList.add('show');
  ed.style.left=Math.max(10,(window.innerWidth-ed.offsetWidth)/2)+'px';
  ed.style.top=Math.max(10,(window.innerHeight-ed.offsetHeight)/2)+'px';
  document.getElementById('ceSaved').textContent='改完点保存，自动备份+审计';
  window.__ceName=name;
}
document.getElementById('ceHd').addEventListener('mousedown',e=>{
  const ed=document.getElementById('charEditor'),r=ed.getBoundingClientRect();
  window.__ceDrag={dx:e.clientX-r.left,dy:e.clientY-r.top};e.preventDefault();});
document.addEventListener('mousemove',e=>{if(!window.__ceDrag)return;const ed=document.getElementById('charEditor');
  ed.style.left=Math.max(0,e.clientX-window.__ceDrag.dx)+'px';ed.style.top=Math.max(0,e.clientY-window.__ceDrag.dy)+'px';});
document.addEventListener('mouseup',()=>{window.__ceDrag=null;});
document.getElementById('btnCeSave').onclick=async()=>{
  const name=window.__ceName;if(!name)return;
  const payload={};
  document.querySelectorAll('#ceBody [data-k]').forEach(el=>{
    const k=el.dataset.k;
    // C89：checkbox 要转布尔，数字字段转 int，空值不覆盖
    let v;
    if(el.type==='checkbox'){ v=el.checked; }
    else if(el.type==='number'){ v=el.value===''?null:Number(el.value); }
    else { v=el.value; }
    if(k.startsWith('static.')){payload.static=payload.static||{};payload.static[k.slice(7)]=v;}
    else payload[k]=v;
  });
  const isNew=String(name).startsWith('__NEW__:');
  const realName=isNew?name.slice(7):name;
  const url=isNew
    ?'/api/character/'+encodeURIComponent(curBook)+'/create'
    :'/api/character/'+encodeURIComponent(curBook)+'/'+encodeURIComponent(name)+'/save';
  if(isNew)payload.name=realName;
  const r=await post(url,payload);
  if(r.ok){
    document.getElementById('ceSaved').textContent=isNew?('✓ 已新建角色 '+r.name):('✓ 已保存 '+r.changed.length+' 项：'+r.changed.join('、'));
    archive=null;toastLocate(isNew?'角色已落盘':'设定已落盘');
    if(isNew)setTimeout(closeCharEditor,600);
  }
  else alert('保存失败：'+(r.error||'未知'));
};
function closeCharEditor(){document.getElementById('charEditor').classList.remove('show');window.__ceName=null;}
document.getElementById('btnCeClose').onclick=closeCharEditor;
document.getElementById('btnCeCancel').onclick=closeCharEditor;

async function showOutline(rel,name){
  const v=document.getElementById('outlineView');
  // 缓存键用完整 rel（避免不同目录同名文件串内容）
  const key='f:'+rel;
  let txt=outlineCache[key];
  if(txt===undefined){
    // 统一走通用读接口（book 根相对路径），outlines/ 与 dna/ materials/ bible/ 都能读
    const d=await get('/api/readfile/'+encodeURIComponent(curBook)+'?rel='+encodeURIComponent(rel));
    txt=d.text||'（空）';outlineCache[key]=txt;
  }
  document.getElementById('outlineTitle').textContent=name;
  const body=document.getElementById('outlineBody');
  // 章纲卡列表传的 rel 是 "02_章纲卡/第01章.md"（缺 outlines/ 前缀），这里补全
  let fullRel=rel;
  if(!/^(outlines|materials|bible|canon|dna|档案)\//.test(rel)){
    if(/^(01_大纲与规划|02_章纲卡)\//.test(rel)) fullRel='outlines/'+rel;
  }
  // 可编辑目录（与后端 ALLOWED_PREFIX 一致）
  const editable=/^(outlines|materials|bible|canon)\//.test(fullRel) && /\.(md|txt|json)$/i.test(fullRel);
  if(editable){
    body.innerHTML=
      '<div style="display:flex;gap:8px;align-items:center;margin-bottom:10px">'+
      '<span style="font-size:11px;color:var(--ink-3)">可直接编辑 · 保存前自动备份</span>'+
      '<button class="btn" id="btnSaveText" style="margin-left:auto;padding:4px 14px;font-size:11px">保存</button>'+
      '<button class="btn ghost" id="btnResetText" style="padding:4px 10px;font-size:11px">还原</button>'+
      '</div>'+
      '<textarea id="outlineEditor" spellcheck="false" style="width:100%;min-height:60vh;border:1px solid var(--line);'+
      'border-radius:6px;padding:14px 16px;font-family:var(--font-read);font-size:14px;line-height:1.8;'+
      'background:var(--paper);color:var(--ink);resize:vertical;outline:none"></textarea>';
    const ta=document.getElementById('outlineEditor');
    ta.value=txt;
    document.getElementById('btnSaveText').onclick=async()=>{
      try{
        const r=await post('/api/edittext/'+encodeURIComponent(curBook),{rel:fullRel,text:ta.value});
        if(r.ok){
          outlineCache[key]=ta.value;   // 同步缓存，避免再读回旧内容
          showToast(`已保存（${r.before_bytes}→${r.after_bytes} 字节，已备份）`);
        }else{ alert('保存失败：'+(r.error||'')); }
      }catch(e){ alert('保存失败：'+e.message); }
    };
    document.getElementById('btnResetText').onclick=()=>{ ta.value=txt; showToast('已还原到上次读取的内容'); };
  }else{
    body.textContent=txt;
  }
  v.style.display='flex';
  document.getElementById('tipbar').style.display='none';
  document.getElementById('editorWrap').style.display='none';
}
function syncTabs(){
  for(const [id,m] of [['tabChapters','chapters'],['tabArchive','archive'],['tabSuspense','suspense'],['tabMemory','memory'],['tabAssets','assets'],['tabTasks','tasks']])
    document.getElementById(id).classList.toggle('on',mode===m);
  document.getElementById('tabOutline').classList.toggle('on',mode==='outline'&&outlineMode==='volume');
  document.getElementById('tabChapterOutline').classList.toggle('on',mode==='outline'&&outlineMode==='chapter');
  if(typeof syncNav==='function')syncNav();  // 新 4-tab 导航跟随 mode 高亮
}

/* 保存三选一：工作稿/定稿/导出（对应宪法目录），乐观锁 + 版本 + 回滚 */
const saveMenu=document.getElementById('saveMenu');
document.getElementById('btnSave').onclick=(e)=>{e.stopPropagation();saveMenu.style.display=saveMenu.style.display==='block'?'none':'block';};
document.addEventListener('click',()=>{saveMenu.style.display='none';});
document.querySelectorAll('.save-opt').forEach(el=>el.onclick=async(e)=>{
  e.stopPropagation();saveMenu.style.display='none';
  if(!curCh)return;
  const target=el.dataset.target;
  let confirm=true;
  if(target==='final')confirm=window.confirm(`将《${curBook}》第 ${curCh} 章封存为定稿？\n工作稿保持不动。建议先跑闸门确认四判据。`);
  else if(target==='export')confirm=window.confirm(`导出第 ${curCh} 章副本到 98_归档/导出/？（不改书库正文）`);
  if(!confirm)return;
  setSaveState('saving'); // O17：请求在途先显示保存中
  let r;
  try{
    r=await post(`/api/chapter/${encodeURIComponent(curBook)}/${curCh}/save`,
      {text:document.getElementById('editor').value,target,confirm:true,expected_md5:curMd5,note:''});
  }catch(e){setSaveState('unsaved','保存失败');throw e;}
  if(!r.ok){
    setSaveState('unsaved','保存失败'); // O17：失败回退
    if(r.error&&r.error.includes('md5')){
      if(window.confirm('文件已被他人改动（md5 不符）。仍要强制覆盖吗？')){
        setSaveState('saving');
        const r2=await post(`/api/chapter/${encodeURIComponent(curBook)}/${curCh}/save`,
          {text:document.getElementById('editor').value,target,confirm:true});
        if(r2.ok)afterSave(r2);else{setSaveState('unsaved','保存失败');alert('保存失败：'+(r2.error||'未知'));}
      }
    }else alert('保存失败：'+(r.error||'未知'));
    return;
  }
  afterSave(r);
});
function afterSave(r){
  curMd5=r.md5;curTarget=r.target;
  updateStatus({chapter:curCh,md5:r.md5,saved:true});
  const lbl={work:'工作稿',final:'定稿',export:'导出'}[r.target]||r.target;
  setSaveState('saved','已保存·'+lbl);
  loadVersions();
}
async function loadVersions(){
  if(!curCh)return;
  const d=await get(`/api/chapter/${encodeURIComponent(curBook)}/${curCh}/versions`);
  const box=document.getElementById('versionList');
  const vs=d.versions||[];
  box.innerHTML=vs.length?vs.map(v=>
    `<div style="display:flex;gap:6px;align-items:center;padding:3px 0;border-bottom:1px dashed var(--line)">
      <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(v.id)}</span>
      <span>${esc(v.md5)}</span>
      ${v.target==='work'?`<button class="gc-keep" data-rb="${esc(v.id)}" style="padding:1px 6px">回滚</button>`:''}
    </div>`).join(''):'<div style="padding:6px 0">暂无历史版本（下次保存开始记录）</div>';
  box.querySelectorAll('[data-rb]').forEach(b=>b.onclick=async()=>{
    if(!window.confirm('回滚工作稿到 '+b.dataset.rb+'？当前版本会先备份。'))return;
    const r=await post(`/api/chapter/${encodeURIComponent(curBook)}/${curCh}/rollback`,{version_id:b.dataset.rb,confirm:true});
    if(r.ok){const d=await get(`/api/chapter/${encodeURIComponent(curBook)}/${curCh}`);
      document.getElementById('editor').value=d.text||'';autoGrow();curMd5=r.md5;
      updateStatus({chapter:curCh,md5:r.md5,saved:true});loadVersions();alert('已回滚');}
    else alert('回滚失败：'+(r.error||'未知'));
  });
}
document.getElementById('btnToggleVersions').onclick=()=>{
  const b=document.getElementById('versionList');
  const open=b.style.display==='block';b.style.display=open?'none':'block';
  document.getElementById('btnToggleVersions').textContent=open?'展开':'收起';
  if(!open)loadVersions();
};
/* 角色卡 AI 补全 */
async function openFillCard(){
  const name=prompt('要补全哪个角色？（需在 characters.json 里）','沈砚');
  if(!name)return;
  const need=prompt('一句话说这个人是什么设定：','建康书铺抄手，穿越者，记得所有人历史上怎么死的。寡言，遇事先算代价。');
  if(!need)return;
  const box=document.getElementById('leftList');
  box.innerHTML='<div class="empty"><span class="spin"></span> 生成中…（喂口径表 + 21属性 + 事实校验）</div>';
  const r=await post('/api/fill_card',{name,need,book:curBook});
  if(!r.ok){box.innerHTML='<div class="empty">失败：'+esc(r.error||'未知')+'</div>';return;}
  const p1=(r.issues||[]).filter(i=>i.level==='P1');
  const head=`<div class="sect">${esc(r.name)} 设定卡（${Object.keys(r.card).length}项｜${r.latency}s）</div>`+
    (p1.length?`<div class="archive-card" style="border-color:var(--danger)">
      <h4 style="color:var(--danger)">${p1.length} 处与口径表冲突，需人工修正</h4>`+
      p1.map(i=>`<div class="kv"><b>${esc(i.field)}</b>：${esc(i.found)}<br>应为：${esc(i.correct)}</div>`).join('')+
      `</div>`
    :`<div class="archive-card" style="border-color:var(--accent)"><h4 style="color:var(--accent)">✓ 未发现与口径表冲突</h4></div>`);
  const rows=Object.entries(r.card).map(([k,v])=>
    `<div class="archive-card"><h4>${esc(k)}</h4><div class="kv">${esc(String(v))}</div></div>`).join('');
  const adoptBtn=p1.length
    ?`<div style="padding:8px 4px;color:var(--danger);font-size:11px">有 ${p1.length} 处口径冲突，修正后才能采纳落盘</div>`
    :`<div style="padding:8px 4px;"><button class="btn" id="btnAdoptCard" style="width:100%">采纳到角色设定（写入 characters.json）</button></div>`;
  box.innerHTML=head+rows+adoptBtn+'<div style="padding:6px 4px;"><button class="btn ghost" id="btnBackCh">返回章节</button></div>';
  document.getElementById('btnBackCh').onclick=()=>{mode='chapters';syncTabs();renderLeft();};
  const bac=document.getElementById('btnAdoptCard');
  if(bac)bac.onclick=async()=>{
    if(!confirm(`把「${name}」的 ${Object.keys(r.card).length} 项候选写入 characters.json？\n只补空缺字段，不覆盖已有值。`))return;
    const a=await post('/api/card_adopt',{name,card:r.card,book:curBook});
    if(a.ok){toastLocate(`已落盘 ${a.added.length} 项：${a.added.join('、')}`);archive=null;bac.textContent='✓ 已采纳';bac.disabled=true;}
    else alert('采纳失败：'+(a.error||'未知'));
  };
}

document.getElementById('btnStyle').onclick=async()=>{
  if(!curCh)return;
  const box=document.getElementById('styleBox');box.style.display='block';
  const body=document.getElementById('styleBody');
  body.innerHTML='<span class="spin"></span> 扫描中…';
  const r=await post('/api/style',{text:document.getElementById('editor').value});
  if(!r.ok){body.textContent='失败：'+(r.error||'未知');return;}
  const fmt=(o,label,unit)=>`
    <div style="margin:10px 0;padding:10px;border:1px solid var(--line);border-radius:var(--radius);background:var(--paper);">
      <div style="font-weight:600;color:${o.ratio>1.5?'var(--danger)':o.ratio>1?'var(--mark)':'var(--accent)'}">
        ${label}：${o.count} ${unit}（${o.per_10k}/万字）</div>
      <div style="color:var(--ink-2);font-size:11px;margin-top:2px">
        真人带上限 ${o.base_max}｜超标 ${o.ratio} 倍</div>
    </div>`;
  let html=fmt(r.short,'1-2字独词句','处')+fmt(r.dangling,'悬空设景短段','段');
  if(r.dangling.samples.length){
    html+='<div style="margin-top:8px;color:var(--ink-2);font-size:11px;">悬空设景样本（只设景/不推进）：</div>';
    html+=r.dangling.samples.map(s=>`<div style="padding:3px 0;color:var(--ink-2)">段${s.para}：${esc(s.text)}</div>`).join('');
  }
  html+=`<div style="margin-top:12px;font-weight:600;color:${r.verdict==='有超标'?'var(--danger)':'var(--accent)'}">判定：${esc(r.verdict)}</div>`;
  html+=`<div style="margin-top:10px;"><button class="btn ghost" id="btnSaveStyle" style="padding:4px 12px;font-size:11px">存为快照</button></div>`;
  body.innerHTML=html;
  document.getElementById('btnSaveStyle').onclick=async()=>{
    const d=await post(`/api/feedback/${encodeURIComponent(curBook)}/${curCh||1}/decide`,
      {source:'style',decision:'accept',item:`文风快照：悬空${r.dangling?.per_10k||0}/万字 判定${r.verdict}`,
       quote:'',reason:JSON.stringify(r).slice(0,400)});
    if(d.ok){const b=document.getElementById('btnSaveStyle');b.textContent='✓已存快照';b.disabled=true;toastLocate('已存：'+d.file.split('/').pop());}
    else alert('落盘失败：'+(d.error||'未知'));
  };
};

/* ===== AI 审稿：结构化问题 + 人机交互式高亮 =====
   规则（用户共识）：闸门绿≠好文章；审稿给的是"可能的问题"，点哪条→正文高亮那条的
   原句与相关句；全选→三类三色；高亮层浮在 textarea 下面，正文仍可编辑/选中。 */
let reviewItems=[], reviewSel=new Set(), reviewAll=false;
const CAT_COLOR=['var(--danger)','#b8863b','var(--accent)'];
function reviewColor(i){return CAT_COLOR[i]||'var(--accent)';}

/* 在 #hlLayer 里按当前选择重建高亮。
   做法：把原文按所有"命中片段"切成区间，每个片段带类别，未命中原样输出；
   用 <mark class=cN> 包住命中片段，其余用文本节点。这样各片段不重叠、可多色。 */
function renderHighlights(){
  const layer=document.getElementById('hlLayer');
  const text=document.getElementById('editor').value||'';
  layer.innerHTML='';

  // 1) 收集当前要显示的片段：{start,len,ci}
  const chosen=reviewAll?reviewItems.map((_,i)=>i):[...reviewSel];
  const spans=[];
  chosen.forEach(i=>{
    const it=reviewItems[i];if(!it)return;
    const cands=[it.quote,...(it.related||[])].filter(Boolean).map(q=>{
      // 前端兜底剥壳：去掉模型套的中英文引号/书名号
      let x=String(q).trim();
      for(let k=0;k<3;k++){const y=x.replace(/^[「」『』“”‘’"'《》<>]+|[「」『』“”‘’"'《》<>]+$/g,'').trim();if(y===x)break;x=y;}
      return x;
    }).filter(q=>q.length>=2);
    cands.forEach(q=>{
      // 找所有出现位置（同一句可能在正文出现多次，全高亮）
      let from=0,pos,anchor=q;
      // 整句找不到就退到前 20 字锚点
      if(text.indexOf(q)===-1 && q.length>20)anchor=q.slice(0,20);
      while((pos=text.indexOf(anchor,from))!==-1){
        let s=pos,len=anchor.length;
        if(anchor!==q && text.slice(pos,pos+q.length)===q){len=q.length;}
        spans.push({start:s,len,ci:it.cat_i});
        from=pos+Math.max(anchor.length,1);
      }
    });
  });
  if(!spans.length){layer.textContent=text?text.replace(/\S/g,'\u00a0'):'';return;}

  // 2) 按起点排序，去掉完全被更长片段包含的短片段
  spans.sort((a,b)=>a.start-b.start||b.len-a.len);
  const kept=[];
  for(const s of spans){
    const ov=kept.find(k=>s.start>=k.start && s.start+s.len<=k.start+k.len);
    if(!ov)kept.push(s);
  }
  // 3) 逐段生成节点：未命中输出等宽空白占位（保持换行），命中输出 mark
  let cursor=0;
  const frag=document.createDocumentFragment();
  for(const s of kept){
    if(s.start<cursor)continue;
    const gap=text.slice(cursor,s.start);
    frag.appendChild(document.createTextNode(gap.replace(/[^\n]/g,'\u00a0')));
    const m=document.createElement('mark');m.className='c'+s.ci;
    m.textContent=text.slice(s.start,s.start+s.len);
    frag.appendChild(m);
    cursor=s.start+s.len;
  }
  const tail=text.slice(cursor);
  frag.appendChild(document.createTextNode(tail.replace(/[^\n]/g,'\u00a0')));
  layer.appendChild(frag);
  layer.classList.toggle('single',!reviewAll&&reviewSel.size<=1);
}
/* textarea 自动撑高：editorWrap 是唯一滚动容器，textarea 与 hlLayer 都在其中随内容滚，
   两者同字体同行高，天然逐字对齐，不需要 transform 补偿。 */
function autoGrow(){
  const e=document.getElementById('editor');
  e.style.height='auto';
  e.style.height=Math.max(e.scrollHeight,document.getElementById('editorWrap').clientHeight-176)+'px';
  const l=document.getElementById('hlLayer');
  if(l){
    l.style.minHeight=e.style.height;
    /* W4 修复：hlLayer 是 absolute，必须跟 textarea 的真实纵向起点对齐。
       textarea 前面有 padding+chHead+margin，固定 top:56px 会错位约一个 chHead 高度，
       导致审稿高亮漂移。用 offsetTop 动态对齐，chHead 高度变化也不怕。 */
    l.style.top=e.offsetTop+'px';
  }
  /* B 稿纸感：纸层 #paperSheet 垫在 chHead 下方、正文外围，随正文高度伸缩。
     纸顶从正文头下沿开始，纸高覆盖正文 + 底部留白。 */
  const sheet=document.getElementById('paperSheet');
  if(sheet){
    const head=document.getElementById('chHead');
    const top=(head?head.offsetTop+head.offsetHeight+8:e.offsetTop-20);
    sheet.style.top=top+'px';
    sheet.style.height=Math.max(600,(e.offsetTop+e.offsetHeight+40)-top)+'px';
  }
}
document.getElementById('editor').addEventListener('input',()=>{autoGrow();renderHighlights();});
window.addEventListener('resize',autoGrow);

function renderReviewUI(){
  const filt=document.getElementById('reviewFilter'),body=document.getElementById('reviewBody');
  // 筛选按钮：全选 + 每条
  filt.innerHTML='<button class="rf '+(reviewAll?'on':'')+'" data-all="1">全选</button>'+
    reviewItems.map((it,i)=>`<button class="rf ${(!reviewAll&&reviewSel.has(i))?'on':''}" data-i="${i}">问题${i+1}</button>`).join('');
  filt.querySelectorAll('[data-all]').forEach(b=>b.onclick=()=>{reviewAll=!reviewAll;reviewSel.clear();renderReviewUI();});
  filt.querySelectorAll('[data-i]').forEach(b=>b.onclick=()=>{
    const i=+b.dataset.i;reviewAll=false;
    if(reviewSel.has(i))reviewSel.delete(i);else reviewSel.add(i);
    renderReviewUI();
  });
  // 问题卡片
  body.innerHTML=reviewItems.map((it,i)=>{
    const on=reviewAll||reviewSel.has(i);
    const hit=it.in_text?'':' <span style="color:var(--mark)">（原句未精确命中正文，高亮可能不准）</span>';
    return `<div class="review-item ${on?'on':''}" data-i="${i}">
      <div class="ri-hd"><span class="ri-no">问题${i+1}</span>
        <span style="font-weight:600;color:${reviewColor(it.cat_i)}">${esc(it.cat)}</span>${hit}</div>
      <div style="color:var(--ink);margin-top:3px">原句：${esc(it.quote||'（无）')}</div>
      <div style="color:var(--ink-2);margin-top:2px">依据：${esc(it.basis||'—')}</div>
      <div style="color:var(--accent);margin-top:2px">建议：${esc(it.suggest||'—')}</div>
      <div style="margin-top:6px;display:flex;gap:5px">
        <button class="gc-keep" data-dec="accept" data-i="${i}">采纳</button>
        <button class="gc-keep" data-dec="reject" data-i="${i}">驳回</button>
        <button class="gc-keep" data-dec="keep" data-i="${i}">保留此修辞</button>
      </div></div>`;
  }).join('')||'<div class="empty">未发现结构化问题。可看下方原始审稿文本。</div>';
  body.querySelectorAll('.review-item').forEach(el=>el.onclick=()=>{
    const i=+el.dataset.i;reviewAll=false;reviewSel=new Set([i]);renderReviewUI();
  });
  body.querySelectorAll('[data-dec]').forEach(b=>b.onclick=async(e)=>{
    e.stopPropagation();
    const i=+b.dataset.i,dec=b.dataset.dec,it=reviewItems[i];
    const r=await post(`/api/feedback/${encodeURIComponent(curBook)}/${curCh||1}/decide`,
      {source:'review',decision:dec,item:it.cat+'：'+(it.suggest||''),quote:it.quote||'',reason:''});
    if(r.ok){b.textContent='✓'+({accept:'采纳',reject:'驳回',keep:'保留'}[dec]);b.style.background='var(--accent)';b.style.color='#fff';
      toastLocate('已落盘：'+r.file.split('/').pop());}
    else alert('落盘失败：'+(r.error||'未知'));
  });
  renderHighlights();
}

/* ===== 写作态 / 审判态（2026-11-30 按马良/Narrale：写作时无右栏）===== */
let uiMode='write';   // write=写作态 / review=审判态 / focus=沉浸态
function setMode(m){
  uiMode=m;
  document.body.classList.remove('mode-write','mode-review','mode-focus');
  document.body.classList.add('mode-'+(m==='focus'?'focus':(m==='review'?'review':'write')));
  // 图标化后不再改文字，改激活态（btnMode 是模式条里的一个图标钮）
  const b=document.getElementById('btnMode');
  if(b)b.classList.toggle('on', m==='review');
  try{localStorage.setItem('moan-mode',m)}catch(e){}
}
// 初始：默认写作态（右栏收起）
setMode((()=>{try{return localStorage.getItem('moan-mode')||'write'}catch(e){return 'write'}})());
document.getElementById('btnMode').onclick=()=>setMode(uiMode==='review'?'write':'review');

/* ===== 正文头功能按钮（对标马良正文区顶栏）===== */
document.getElementById('chhStyle').onclick=()=>document.getElementById('btnStyle').click();
document.getElementById('chhReview').onclick=()=>document.getElementById('btnReview').click();
document.getElementById('chhTimeline').onclick=()=>{
  const b=document.getElementById('btnMode'); // 时间线检查复用章节右键里的能力
  checkTimeline();
};

/* ===== 模式条其余按钮（对标马良图标条）===== */
// 写作：回到章节 tab + 写作态
document.getElementById('mbWrite').onclick=()=>{
  setMode('write');
  document.getElementById('tabChapters').click();
  document.querySelectorAll('#modebar .mb').forEach(e=>e.classList.remove('on'));
  document.getElementById('mbWrite').classList.add('on');
};
// 目录：切到章节列表（章节 tab），保留当前模式
document.getElementById('mbOutline').onclick=()=>{
  document.getElementById('tabChapters').click();
  document.querySelectorAll('#modebar .mb').forEach(e=>e.classList.remove('on'));
  document.getElementById('mbOutline').classList.add('on');
};
// 章纲：切到章纲 tab
document.getElementById('mbZhanggang').onclick=()=>{
  document.getElementById('tabChapterOutline').click();
  document.querySelectorAll('#modebar .mb').forEach(e=>e.classList.remove('on'));
  document.getElementById('mbZhanggang').classList.add('on');
};
// 工具：打开创作工具箱
document.getElementById('mbTools').onclick=()=>{
  document.getElementById('btnToolbox').click();
};
// 搜索：聚焦左栏搜索框
document.getElementById('mbSearch').onclick=()=>{
  const q=document.getElementById('q');
  if(q){ q.focus(); q.select(); }
};
// 沉浸态：Esc 或点按钮退出
document.getElementById('btnFocus').onclick=()=>setMode(uiMode==='focus'?'write':'focus');
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&uiMode==='focus')setMode('write');});
// 点"AI审稿/跑闸门"自动进审判态（让右栏滑出）
function openReview(){ if(uiMode==='write'||uiMode==='focus')setMode('review'); }

document.getElementById('btnReview').onclick=async()=>{
  if(!curCh)return;
  openReview();
  const box=document.getElementById('reviewBox');box.style.display='block';
  document.getElementById('reviewBody').innerHTML='<span class="spin"></span> 审稿中…（分三类、附原句、不打分）';
  document.getElementById('reviewFilter').innerHTML='';
  const r=await post('/api/review',{chapter_text:document.getElementById('editor').value});
  if(!r.ok){document.getElementById('reviewBody').textContent='失败：'+(r.error||'未知');return;}
  reviewItems=r.items||[];
  reviewSel=new Set();reviewAll=false;
  renderReviewUI();
  if(!reviewItems.length && r.text){
    const body=document.getElementById('reviewBody');
    body.innerHTML='<pre style="white-space:pre-wrap;color:var(--ink-2)">'+esc(r.text)+'</pre>';
  }
};

/* 保留白名单（马良"保留这种修辞"否决权的本地版）：用户点了保留的项，下次闸门标灰 */
/* 保留白名单：落盘到 canon/waivers.json（宪法铁律5），localStorage 只作离线兜底 */
let keepSet=new Set(JSON.parse(localStorage.getItem('moan-keep')||'[]'));
async function loadWaivers(){
  try{const d=await get('/api/waivers/'+encodeURIComponent(curBook));
    if(d.ok && Array.isArray(d.waivers?.items)){keepSet=new Set(d.waivers.items);
      localStorage.setItem('moan-keep',JSON.stringify([...keepSet]));}}
  catch(e){}
}
function keepKey(row){return (row.tool||'')+'|'+(row.check||'');}
function renderGateRows(rows){
  const box=document.getElementById('issues');
  if(!rows.length){box.innerHTML='<div class="empty">无阻断问题</div>';return;}
  box.innerHTML='<div class="gate-hint">点卡片看证据｜「保留」= 这条是我有意的写法（下次标灰，仍列出来）· P2为提示非阻断</div>'+
    rows.map((row,i)=>{
      const key=keepKey(row),kept=keepSet.has(key);
      const lvl=row.p0?'p0':row.p1?'p1':'p2',lbl=`P${row.p0?0:row.p1?1:2}`;
      const st=(row.status||'').toUpperCase();
      const evs=(row.tail||[]).map(l=>{
        const m=l.match(/\[(P[012])\]/);
        const lv=m?m[1].toLowerCase():lvl;
        return `<div class="ev ${lv}"><span class="ev-lv">${lv.toUpperCase()}</span>${esc(l.replace(/^\s*\[P[012]\]\s*/,''))}</div>`;
      }).join('');
      return `<div class="gate-card ${kept?'kept':''}" data-k="${esc(key)}">
        <div class="gc-hd" onclick="this.parentNode.classList.toggle('open')">
          <span class="gc-name">${esc(row.check||row.tool||'检查')}</span>
          <span class="gc-status ${st==='FAIL'?'FAIL':'OK'}">${esc(st||lbl)}</span>
          <span class="lv ${lvl}">${lbl}</span>
          <button class="gc-keep ${kept?'on':''}" onclick="event.stopPropagation();toggleKeep('${esc(key)}')">${kept?'已保留':'保留'}</button>
        </div>
        <div class="gc-body"><div style="color:var(--ink-2);margin-bottom:5px">工具：${esc(row.tool||'')}${row.nonblocking?'｜非阻断':''}</div>${evs||'<div class="ev">（无明细 tail）</div>'}</div>
      </div>`;
    }).join('');
}
async function toggleKeep(key){
  if(keepSet.has(key))keepSet.delete(key);else keepSet.add(key);
  localStorage.setItem('moan-keep',JSON.stringify([...keepSet]));
  // 落盘到 canon/waivers.json（换机器/清缓存不丢）
  await post('/api/waivers/'+encodeURIComponent(curBook),{items:[...keepSet]});
  // 同时写一条反馈到 05_审核台/feedback/（宪法铁律5）
  await post(`/api/feedback/${encodeURIComponent(curBook)}/${curCh||1}/decide`,
    {source:'gate',decision:keepSet.has(key)?'keep':'reject',item:key,quote:'',reason:'闸门证据卡保留/取消'});
  document.querySelectorAll(`.gate-card[data-k="${CSS.escape(key)}"]`).forEach(c=>{
    c.classList.toggle('kept',keepSet.has(key));
    const b=c.querySelector('.gc-keep');b.classList.toggle('on',keepSet.has(key));
    b.textContent=keepSet.has(key)?'已保留':'保留';
  });
}
document.getElementById('btnGate').onclick=async()=>{
  if(!curCh)return;
  openReview();
  document.getElementById('gateSum').innerHTML='<div class="empty"><span class="spin"></span> 检查中…</div>';
  const r=await post(`/api/gate/${encodeURIComponent(curBook)}/${curCh}`,{});
  const bad=r.p0>0||r.p1>0;
  document.getElementById('gateSum').innerHTML=`<div class="verdict ${bad?'bad':'ok'}">${esc(r.verdict)}</div><div class="counts">P0 ${r.p0}｜P1 ${r.p1}｜P2 ${r.p2}｜${r.rows.length} 项需处理</div>`;
  document.getElementById('gateMeta').textContent=`exit=${r.exit}`;
  renderGateRows(r.rows||[]);
};

/* 选中段浮层+重写（spine 脊梁句通过输入框带 spine: 前缀可选） */
const editor=document.getElementById('editor'),selBar=document.getElementById('selBar');
/* 输入时实时更新底部字数 + 标记未保存 */
editor.addEventListener('input',()=>{
  const txt=editor.value;
  const han=(txt.match(/[\u4e00-\u9fff]/g)||[]).length;
  const w=document.getElementById('wordStatus');if(w)w.textContent=`${han} 字`;
  const tw=document.getElementById('topWords');if(tw)tw.textContent=`${han.toLocaleString()}字`;
  setSaveState('unsaved'); // O17：输入即未保存（保留圆点）
});
editor.addEventListener('mouseup',()=>{
  const s=editor.selectionStart,e=editor.selectionEnd;
  if(e-s<2){selBar.classList.remove('show');return;}
  selRange={start:s,end:e,text:editor.value.slice(s,e)};
  document.getElementById('selChars').textContent=(e-s);
  const r=editor.getBoundingClientRect();
  selBar.style.left=Math.min(window.innerWidth-400,r.left+r.width/2-170)+'px';
  selBar.style.top=Math.max(8,r.top-52)+'px';selBar.classList.add('show');
  document.getElementById('selInstruction').focus();
});
/* 重写工作台（O4）：选中段 → 三栏浮层；采用机制沿用 pendingRewrite，不推翻 */
const studio=document.getElementById('rewriteStudio');
let rewriteHistory=[];
function openStudio(){
  studio.classList.add('show');
  // 居中
  studio.style.left=Math.max(10,(window.innerWidth-studio.offsetWidth)/2)+'px';
  studio.style.top=Math.max(10,(window.innerHeight-studio.offsetHeight)/2)+'px';
  document.getElementById('rsOrig').textContent=selRange.text;
  document.getElementById('rsCost').innerHTML=`选中 <b>${selRange.text.length}</b> 字｜改写不自动改正文，采用才写入`;
  document.getElementById('rsMeta').textContent=`第 ${curCh||'?'} 章`;
  rewriteHistory=[];document.getElementById('rsHist').textContent='（尚无）';
  document.getElementById('rsNew').textContent='点「再改一版」开始';
  pendingRewrite=null;
}
// 浮层可拖动（同 selectBar 逻辑）
document.getElementById('rsHd').addEventListener('mousedown',e=>{
  if(e.target.closest('button'))return;
  const r=studio.getBoundingClientRect();window.__rsDrag={dx:e.clientX-r.left,dy:e.clientY-r.top};e.preventDefault();
});
document.addEventListener('mousemove',e=>{if(!window.__rsDrag)return;
  studio.style.left=Math.max(0,e.clientX-window.__rsDrag.dx)+'px';
  studio.style.top=Math.max(0,e.clientY-window.__rsDrag.dy)+'px';});
document.addEventListener('mouseup',()=>{window.__rsDrag=null;});
// 快捷要求标签
document.querySelectorAll('.rs-quick').forEach(q=>q.onclick=()=>{
  const ta=document.getElementById('rsInstruction');
  ta.value=ta.value?ta.value+'；'+q.dataset.q:q.dataset.q;ta.focus();
});
async function doRewrite(){
  if(!selRange||!studio.classList.contains('show'))return;
  const v=editor.value,before=v.slice(Math.max(0,selRange.start-300),selRange.start),after=v.slice(selRange.end,selRange.end+300);
  const instr=document.getElementById('rsInstruction').value.trim();
  const spine=document.getElementById('rsSpine').value.trim();
  document.getElementById('rsNew').innerHTML='<span class="spin"></span> 重写中…';
  const r=await post('/api/rewrite',{selected:selRange.text,instruction:instr,before,after,spine,book:curBook});
  if(r.ok){
    pendingRewrite=r.text;
    document.getElementById('rsNew').textContent=r.text;
    rewriteHistory.push({text:r.text,instr,latency:r.latency});
    const hist=document.getElementById('rsHist');
    hist.innerHTML=rewriteHistory.map((h,i)=>`<div style="padding:2px 0;border-bottom:1px dashed var(--line)">#${i+1} ${esc(h.instr||'默认')}｜${h.latency||'?'}s</div>`).join('');
    document.getElementById('rsCost').innerHTML=`选中 <b>${selRange.text.length}</b> 字 → 改写 <b>${r.text.length}</b> 字｜${r.latency||'?'}s`;
  }else{
    document.getElementById('rsNew').textContent='失败：'+(r.error||'未知');pendingRewrite=null;
  }
}
document.getElementById('btnRsRetry').onclick=doRewrite;
document.getElementById('btnRsAdopt').onclick=()=>{
  if(!pendingRewrite||!selRange)return;
  const v=editor.value;editor.value=v.slice(0,selRange.start)+pendingRewrite+v.slice(selRange.end);
  autoGrow();updateStatus({chapter:curCh,saved:false});
  studio.classList.remove('show');pendingRewrite=null;selRange=null;
  toastLocate('已采用重写，记得点「保存」落盘');
};
function closeStudio(){studio.classList.remove('show');pendingRewrite=null;selRange=null;}
document.getElementById('btnRsDiscard').onclick=closeStudio;
document.getElementById('btnRsClose').onclick=closeStudio;
document.getElementById('btnRewrite').onclick=async()=>{
  if(!selRange)return;selBar.classList.remove('show');
  // 兼容旧的 spine: 前缀（从选中浮层带来的）
  const old=document.getElementById('selInstruction').value.trim();
  if(old.startsWith('spine:')){const p=old.slice(6).split('|');document.getElementById('rsInstruction').value=p[0]||'';document.getElementById('rsSpine').value=(p[1]||'').trim();}
  else if(old){document.getElementById('rsInstruction').value=old;}
  openStudio();
  await doRewrite();
};

/* 对话 */
function addMsg(role,text){const log=document.getElementById('chatlog');if(log.querySelector('.empty'))log.innerHTML='';
  const d=document.createElement('div');d.className='msg '+role;d.textContent=text;log.appendChild(d);log.scrollTop=log.scrollHeight;}
async function ask(){const inp=document.getElementById('chatInput'),q=inp.value.trim();if(!q)return;inp.value='';addMsg('me',q);addMsg('ai','思考中…');
  const r=await post('/api/chat',{question:q,chapter_text:document.getElementById('editor').value});
  const msgs=document.querySelectorAll('#chatlog .msg.ai');const m=msgs[msgs.length-1];
  m.textContent=r.ok?r.text:('失败：'+(r.error||'未知'));
  if(r.ok){
    const b=document.createElement('button');b.className='gc-keep';b.textContent='存为设定/待办';
    b.style.cssText='margin-top:6px;font-size:11px';
    b.onclick=async()=>{
      const d=await post(`/api/feedback/${encodeURIComponent(curBook)}/${curCh||1}/decide`,
        {source:'chat',decision:'accept',item:q.slice(0,120),quote:'',reason:r.text.slice(0,300)});
      if(d.ok){b.textContent='✓已落盘';b.disabled=true;toastLocate('已存：'+d.file.split('/').pop());}
      else alert('落盘失败：'+(d.error||'未知'));
    };
    m.appendChild(b);
  }}
document.getElementById('btnChat').onclick=ask;
document.getElementById('chatInput').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();ask();}};

/* 浮窗与弹窗 → 已抽到 /js/float-windows.js */

/* 启动 */
init();