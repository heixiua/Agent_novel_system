/* 墨案 · 章纲栏工具（像素级对标马良，2026-11-30）
 * 搜索章纲 / ＋→创建卷·创建章纲（弹窗对齐截图4/5）。
 * 创建走 /api/edittext（已有：备份+审计+读回），不新建后端 API。
 * 依赖全局：curBook / esc / get / post / showToast / renderLeft。
 */

function zgVolFiles() {
  // 从当前 outlines 缓存推卷号（卷纲_第N卷.md / 卷弧_第N卷.md）
  const files = (window.M?.state?.outlines && Array.isArray(M.state.outlines)) ? M.state.outlines : (Array.isArray(outlines) ? outlines : []);
  const nums = files.map(f => { const m = (f.name||'').match(/第(\d+)卷/); return m ? +m[1] : 0; }).filter(Boolean);
  return { files, maxVol: nums.length ? Math.max(...nums) : 0, count: new Set(nums).size };
}

async function zgCreateVolume() {
  const title = (document.getElementById('volTitle')?.value || '').trim();
  if (!title) { showToast('卷标题必填'); return; }
  const { maxVol } = zgVolFiles();
  const nextN = maxVol + 1;
  const insert = document.getElementById('volInsert')?.value || 'end';
  const n = insert === 'before' ? 1 : nextN;
  const desc = (document.getElementById('volDesc')?.value || '').trim();
  const rel = `outlines/01_大纲与规划/卷纲_第${n}卷.md`;
  const text = `# 卷纲 · 第${n}卷《${title}》\n\n${desc ? '> ' + desc + '\n\n' : ''}## 本卷核心冲突\n\n（待补）\n\n## 本卷主角代价\n\n（待补）\n\n## 卷末反转\n\n（待补）\n`;
  const r = await post('/api/edittext/' + encodeURIComponent(curBook), { rel, text });
  if (r.ok) {
    document.getElementById('volCreateMask').classList.remove('show');
    showToast(`已创建第${n}卷《${title}》`);
    if (typeof renderLeft === 'function') renderLeft();
  } else showToast('创建失败：' + (r.error || '未知'));
}

async function zgCreateCard() {
  const title = (document.getElementById('cardTitle')?.value || '').trim();
  if (!title) { showToast('章节标题必填'); return; }
  const vol = document.getElementById('cardVol')?.value || '1';
  const insert = document.getElementById('cardInsert')?.value || 'end';
  // 找现有最大章号，新章 = max+1 或 1（开头）
  const files = (Array.isArray(outlines) ? outlines : []);
  const nums = files.map(f => { const m=(f.rel||'').match(/第(\d+)章/); return m?+m[1]:0; }).filter(Boolean);
  const maxCh = nums.length ? Math.max(...nums) : 0;
  const n = insert === 'start' ? 1 : maxCh + 1;
  const rel = `outlines/02_章纲卡/第${String(n).padStart(2,'0')}章.md`;
  const text = `# 章纲卡 · 第${String(n).padStart(2,'0')}章《${title}》（写手指令）\n\n> 所属：第${vol}卷\n\n## 一、章节作用\n\n（待补）\n\n## 二、章节梗概\n\n（待补）\n\n## 三、给写手的硬规则\n\n（待补）\n\n## 四、场景拍\n\n### 拍1\n\n（待补）\n\n## 五、伏笔\n\n（待补）\n\n## 六、元数据\n\n（待补）\n`;
  const r = await post('/api/edittext/' + encodeURIComponent(curBook), { rel, text });
  if (r.ok) {
    document.getElementById('cardCreateMask').classList.remove('show');
    showToast(`已创建第${n}章章纲《${title}》`);
    if (typeof renderLeft === 'function') renderLeft();
  } else showToast('创建失败：' + (r.error || '未知'));
}

document.addEventListener('DOMContentLoaded', () => {
  // 通用关闭
  document.querySelectorAll('[data-close]').forEach(b => b.onclick = () => {
    document.getElementById(b.dataset.close)?.classList.remove('show');
  });
  // 加号菜单（在章纲 tab 渲染后动态绑定，用事件委托兼容重渲染）
  document.addEventListener('click', e => {
    if (e.target.id === 'zgAdd' || e.target.id === 'setAdd' || e.target.id === 'chAdd') {
      const mid = e.target.id === 'zgAdd' ? 'zgAddMenu' : (e.target.id === 'setAdd' ? 'setAddMenu' : 'chAddMenu');
      const m = document.getElementById(mid);
      if (m) m.style.display = m.style.display === 'none' ? 'block' : 'none';
      return;
    }
    // 目录加号（对标马良：创建卷/添加章节到当前卷）
    const chAct = e.target.closest('#chAddMenu [data-act]');
    if (chAct) {
      document.getElementById('chAddMenu').style.display = 'none';
      if (chAct.dataset.act === 'vol') {
        document.getElementById('volInsert').value = 'end';
        document.getElementById('volCreateMask').classList.add('show');
      } else if (typeof addChapter === 'function') addChapter(1);
      return;
    }
    // 设定栏加号三选项（对标马良：新建设定/新建角色/新建悬念）
    const setAct = e.target.closest('#setAddMenu [data-act]');
    if (setAct) {
      document.getElementById('setAddMenu').style.display = 'none';
      const a = setAct.dataset.act;
      if (a === 'role') { if (typeof newCharacter === 'function') newCharacter(); }
      else if (a === 'suspense') { if (typeof addSuspense === 'function') addSuspense(); }
      else showToast('新建设定：设定类型体系已抓全（9大类+子类），悬浮卡待接入');
      return;
    }
    const item = e.target.closest('#zgAddMenu [data-act]');
    if (item) {
      document.getElementById('zgAddMenu').style.display = 'none';
      if (item.dataset.act === 'vol') {
        const { count } = zgVolFiles();
        document.getElementById('volCount').textContent = `已有 ${count} 个卷`;
        document.getElementById('volCreateMask').classList.add('show');
      } else {
        const { maxVol } = zgVolFiles();
        const sel = document.getElementById('cardVol');
        sel.innerHTML = Array.from({length: Math.max(1,maxVol)}, (_,i)=>`<option value="${i+1}">第${i+1}卷</option>`).join('');
        document.getElementById('cardVolNote').textContent = `该卷当前有 1 个章纲`;
        document.getElementById('cardCreateMask').classList.add('show');
      }
      return;
    }
  });
  const vc = document.getElementById('volCreateConfirm'); if (vc) vc.onclick = zgCreateVolume;
  const cc = document.getElementById('cardCreateConfirm'); if (cc) cc.onclick = zgCreateCard;
  // 章节标题输入时更新预览
  const ct = document.getElementById('cardTitle');
  if (ct) ct.oninput = () => {
    const pv = document.getElementById('cardPreview');
    if (pv) pv.textContent = `新章纲：${ct.value || '（标题）'} · 将添加到所选卷`;
  };
});
