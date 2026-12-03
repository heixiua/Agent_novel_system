import { chromium } from 'file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs';
const browser = await chromium.launch({ executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message));
const results = [];
const check = (n, c, e = '') => results.push(`${c ? 'PASS' : 'FAIL'} ${n}${e ? ' | ' + e : ''}`);
try {
  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
  if (await page.locator('input[type=password]').count()) {
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill('admin');
    await page.getByRole('button', { name: '登录' }).click();
    await page.waitForTimeout(1800);
  }
  const href = (await page.locator('a[href]').evaluateAll(els => els.map(e => e.getAttribute('href')))).find(h => h && h.startsWith('/books/'));
  await page.goto('http://127.0.0.1:5173' + href, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1200);
  check('进入工作台', await page.locator('textarea').count() > 0);

  // 顶栏 AI 会话按钮
  const aiBtn = page.getByRole('button', { name: 'AI 会话' });
  check('顶栏 AI 会话按钮存在', await aiBtn.count() > 0);
  await aiBtn.click();
  await page.waitForTimeout(800);
  check('右侧会话面板打开', await page.getByText('默认智能体').count() > 0);
  check('会话输入框存在', await page.getByPlaceholder(/说要做什么/).count() > 0);
  check('新建会话按钮存在', await page.getByTitle('新建会话').count() > 0);

  // 新建会话
  await page.getByTitle('新建会话').click();
  await page.waitForTimeout(1000);
  const input = page.getByPlaceholder(/说要做什么/);
  check('新建后可输入', await input.count() > 0);

  // 4 技能 chip
  const skills = ['开书', '续写并同步', '去AI味', '章节诊断'];
  let sk = 0;
  for (const s of skills) if (await page.getByRole('button', { name: s, exact: true }).count()) sk++;
  check('4 技能入口齐全', sk === 4, `${sk}/4`);
  await page.getByRole('button', { name: '章节诊断', exact: true }).click();
  await page.waitForTimeout(300);
  const prefilled = await input.inputValue();
  check('点技能预填消息', prefilled.includes('诊断'), prefilled.slice(0, 40));

  // 发一条只读问题
  await input.fill('这本书主角是谁？只回答，不要改任何文件。');
  await page.getByRole('button', { name: '发送' }).click();
  let gotReply = false;
  for (let i = 0; i < 60; i++) { await page.waitForTimeout(2000); if (await page.getByText('我', { exact: true }).count() > 0) { gotReply = true; break; } }
  check('发送消息并收到回复', gotReply);
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
