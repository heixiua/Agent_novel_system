/* 墨案 · 定向续写（O9，2026-11-30）
 * 四种意图：顺着写/回收旧线索/对手下一步/参考作品。
 * 后端 /api/continue 自动装配 memory_guard 防失忆材料；这里只做选择+展示+采用。
 * 采用=追加到 textarea 末尾（人不确认不写正文），与重写采用机制一致。
 * 依赖全局：curBook / curCh / esc / get / post / showToast / setSaveState。
 */
let contIntent = 'direct';
let contDraft = '';

document.addEventListener('DOMContentLoaded', () => {
  const open = document.getElementById('chhContinue');
  if (open) open.onclick = () => {
    document.getElementById('contPanel').classList.add('show');
    document.getElementById('contResult').style.display = 'none';
    document.getElementById('contStatus').textContent = '';
  };
  const close = document.getElementById('contClose');
  if (close) close.onclick = () => document.getElementById('contPanel').classList.remove('show');

  document.querySelectorAll('#contPanel .cont-intent').forEach(el => {
    el.onclick = () => {
      document.querySelectorAll('#contPanel .cont-intent').forEach(x => x.classList.remove('on'));
      el.classList.add('on');
      contIntent = el.dataset.intent;
      document.getElementById('contRefWrap').style.display = (contIntent === 'reference') ? 'block' : 'none';
    };
  });

  const go = document.getElementById('contGo');
  if (go) go.onclick = async () => {
    const editor = document.getElementById('editor');
    const tail = (editor ? editor.value : '').trim();
    if (!tail) { document.getElementById('contStatus').textContent = '正文为空，先写点内容'; return; }
    const status = document.getElementById('contStatus');
    status.textContent = '生成中…';
    go.disabled = true;
    try {
      const r = await post('/api/continue', {
        tail, book: curBook, chapter: curCh || 1, intent: contIntent,
        reference: (document.getElementById('contRef') || {}).value || ''
      });
      go.disabled = false;
      if (!r.ok) { status.textContent = '失败：' + (r.error || '未知'); return; }
      status.textContent = `完成（${r.latency || '?'}s）`;
      contDraft = r.text;
      const g = r.guard || {};
      document.getElementById('contGuard').textContent =
        `防失忆装配：基线${g.baseline || 0}字 / 禁重复${g.no_repeat || 0}字 / 伏笔${g.foreshadow || 0}字`;
      document.getElementById('contText').textContent = contDraft;
      document.getElementById('contResult').style.display = 'block';
    } catch (e) {
      go.disabled = false;
      status.textContent = '失败：' + (e.message || e);
    }
  };

  const discard = document.getElementById('contDiscard');
  if (discard) discard.onclick = () => {
    contDraft = '';
    document.getElementById('contResult').style.display = 'none';
  };
  const adopt = document.getElementById('contAdopt');
  if (adopt) adopt.onclick = () => {
    if (!contDraft) return;
    const editor = document.getElementById('editor');
    editor.value = editor.value.replace(/\s+$/, '') + '\n\n' + contDraft;
    if (typeof autoGrow === 'function') autoGrow();
    if (typeof updateStatus === 'function') updateStatus({ saved: false });
    if (typeof setSaveState === 'function') setSaveState('unsaved', '未保存');
    document.getElementById('contPanel').classList.remove('show');
    if (typeof showToast === 'function') showToast('续写已追加到正文，记得保存');
  };
});
