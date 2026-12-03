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
  await page.getByRole('button', { name: '设定', exact: true }).click();
  await page.waitForTimeout(400);

  await page.locator('button[title="新建（设定/角色/悬念）"]').click();
  await page.waitForTimeout(300);
  const newChar = page.getByText('新建角色', { exact: true });
  check('新建角色菜单项出现', await newChar.count() > 0);
  await newChar.first().click();
  await page.waitForTimeout(400);

  check('角色专用卡标题', await page.getByText('新建角色', { exact: true }).count() > 0);
  check('角色定位下拉', await page.getByText('角色定位').count() > 0);
  check('外貌字段', await page.getByText('外貌', { exact: true }).count() > 0);
  check('身世经历字段', await page.getByText('身世经历').count() > 0);
  for (const f of ['性格', '目标', '内在冲突', '隐藏秘密', '弱点']) {
    check(`多值字段 ${f}`, await page.getByText(f, { exact: true }).count() > 0);
  }
  check('立绘按钮', await page.getByTitle('立绘').count() > 0);
  check('角色卡怎么填按钮', await page.getByTitle('角色卡怎么填').count() > 0);
  check('对AI隐藏开关', await page.getByText('对 AI 隐藏').count() > 0);
  check('按卷渐进开放', await page.getByText('按卷渐进开放').count() > 0);

  // 填字段 + 保存 + 落库验证
  await page.getByPlaceholder('角色名').fill('E2E测试角色');
  await page.getByPlaceholder('一两句话的简短总结...').fill('测试用角色');
  const plusBtns = page.getByText('+ 新增');
  check('多值+新增按钮存在', await plusBtns.count() === 5, `count=${await plusBtns.count()}`);
  const save = page.getByRole('button', { name: '保存更改' });
  await save.first().click();
  await page.waitForTimeout(400);
  const tok = await page.evaluate(() => localStorage.getItem('novel.token'));
  const list = await page.evaluate(async (t) => {
    const r = await fetch('/api/books/' + location.pathname.split('/').pop() + '/assets', { headers: { Authorization: 'Bearer ' + t } });
    return r.json();
  }, tok);
  const created = (list.assets || []).some((a) => a.kind === 'character' && a.summary === '测试用角色');
  check('角色资产真落库', created, `total=${(list.assets||[]).length}`);
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
