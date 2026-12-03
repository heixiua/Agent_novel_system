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
  await page.getByRole('button', { name: '文档', exact: true }).click();
  await page.waitForTimeout(600);

  // 点番茄文风（官方文档叶子）
  const fanqie = page.getByRole('button', { name: /番茄文风/ }).first();
  check('番茄文风叶子可点', await fanqie.count() > 0);
  await fanqie.click();
  await page.waitForTimeout(500);
  const body = await page.locator('body').innerText();
  check('真源全文显示', body.includes('你是一位熟悉番茄网文风格') && body.includes('2000字以内'), `len=${body.length}`);
  check('真源徽标', await page.getByText('真源', { exact: true }).count() > 0);
  check('只读徽标', await page.getByText('只读', { exact: false }).count() > 0);

  // 点知乎文风（诚实占位）
  const zhihu = page.getByRole('button', { name: /知乎文风/ }).first();
  if (await zhihu.count()) {
    await zhihu.click();
    await page.waitForTimeout(400);
    const body2 = await page.locator('body').innerText();
    check('未抓到文档诚实标注', body2.includes('未抓到正文全文') && body2.includes('不编造'));
  }
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
