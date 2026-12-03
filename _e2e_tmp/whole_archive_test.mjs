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

  const btn = page.locator('button[title="全书档案"]');
  check('全书档案按钮存在', await btn.count() > 0);
  await btn.click();
  await page.waitForTimeout(1200);
  check('弹窗标题', await page.getByText('全书档案', { exact: true }).count() > 0);
  for (const t of ['现状', '随章变化', '数值']) {
    check(`tab ${t}`, await page.getByRole('button', { name: new RegExp(t) }).count() > 0);
  }
  // 条目真数据渲染（现状 tab 默认，含角色名+来源）
  const body = await page.locator('body').innerText();
  check('真数据渲染（含来源脚注）', body.includes('character_state.json') || body.includes('数据来源'));
  // 切 tab
  await page.getByRole('button', { name: /随章变化/ }).click();
  await page.waitForTimeout(300);
  const body2 = await page.locator('body').innerText();
  check('切 tab 有内容', body2.includes('第') && body2.includes('章'));
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
