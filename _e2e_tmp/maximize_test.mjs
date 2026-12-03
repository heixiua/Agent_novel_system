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

  // 新建设定 → AssetEditor
  await page.locator('button[title="新建（设定/角色/悬念）"]').click();
  await page.waitForTimeout(300);
  await page.getByText('新建设定', { exact: true }).click();
  await page.waitForTimeout(400);
  const maxBtn = page.getByTitle('最大化设定窗口');
  check('最大化按钮存在', await maxBtn.count() > 0);
  // 卡片容器：fixed 且宽度随最大化变化。取含"拖动 · 双击收起"的父容器
  const card = page.locator('div.fixed').filter({ hasText: '拖动 · 双击收起' }).first();
  const w0 = (await card.boundingBox()).width;
  await maxBtn.click();
  await page.waitForTimeout(300);
  const w1 = (await card.boundingBox()).width;
  check('最大化后宽度变大', w1 > w0 + 200, `${Math.round(w0)}→${Math.round(w1)}`);
  check('还原按钮出现', await page.getByTitle('还原窗口').count() > 0);
  await page.getByTitle('还原窗口').click();
  await page.waitForTimeout(300);
  const w2 = (await card.boundingBox()).width;
  check('还原后宽度恢复', Math.abs(w2 - w0) < 5, `${Math.round(w2)}≈${Math.round(w0)}`);
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
