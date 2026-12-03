/* 墨案 · UI 外壳（toast / 转义 / 明暗 / 横格线）
 *
 * 从 index.html 抽出（2026-11-30，M3 拆文件）。
 * 这些函数无业务依赖，最先迁移。
 */

/* 轻量 toast：右下角浮出 2 秒自动消失（用于状态切换等即时反馈） */
function showToast(msg){
  let t=document.getElementById('__toast');
  if(!t){
    t=document.createElement('div');
    t.id='__toast';
    t.style.cssText='position:fixed;right:20px;bottom:52px;z-index:9999;background:var(--ink);color:var(--panel);'+
      'font-size:12px;padding:8px 14px;border-radius:6px;box-shadow:0 4px 12px rgba(0,0,0,.15);'+
      'opacity:0;transition:opacity .18s;pointer-events:none;max-width:60vw;';
    document.body.appendChild(t);
  }
  t.textContent=msg;
  t.style.opacity='1';
  clearTimeout(t._h);
  t._h=setTimeout(()=>{t.style.opacity='0';},2000);
}

/* HTML 转义（所有拼 innerHTML 的地方都要用） */
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}

/* 明暗切换（抄马良 html.light/html.dark + localStorage） */
(function initTheme(){
  const savedTheme=localStorage.getItem('moan-theme')||'light';
  document.documentElement.className=savedTheme;
  const btn=document.getElementById('btnTheme');
  if(btn)btn.onclick=()=>{
    const now=document.documentElement.className==='dark'?'light':'dark';
    document.documentElement.className=now;
    localStorage.setItem('moan-theme',now);
  };
})();

/* 横格线开关（古籍抄本，有人要有人不要） */
function applyRule(on){document.body.classList.toggle('rule-on',!!on)}
(function initRule(){
  applyRule((()=>{try{return localStorage.getItem('moan-rule')==='1'}catch(e){return false}})());
  const btn=document.getElementById('btnRule');
  if(btn)btn.onclick=()=>{
    const on=!document.body.classList.contains('rule-on');
    applyRule(on);
    try{localStorage.setItem('moan-rule',on?'1':'0')}catch(e){}
  };
})();
