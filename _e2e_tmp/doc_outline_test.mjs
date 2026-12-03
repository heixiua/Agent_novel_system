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
  await page.waitForTimeout(500);
  // 开第1章档案
  const leaf = page.getByRole('button', { name: /001-第1章/ }).first();
  await leaf.click();
  await page.waitForTimeout(1000);

  check('文档大纲标题', await page.getByText('文档大纲', { exact: true }).count() > 0);
  check('收起大纲按钮', await page.getByTitle('收起文档大纲').count() > 0);
  // 大纲条目（tag 按钮）—— 大纲树里的 tag 与内容里的 tag 同文本，取带 title 的大纲按钮
  const outlineItems = page.locator('div.w-\\[150px\\] button');
  const n = await outlineItems.count();
  check('大纲条目渲染', n > 0, `count=${n}`);
  // 点第一个大纲条目，验证滚动（scrollIntoView 不改 DOM，验证点击不报错即可）
  if (n > 0) { await outlineItems.first().click(); await page.waitForTimeout(200); }
  // 收起
  await page.getByTitle('收起文档大纲').click();
  await page.waitForTimeout(300);
  check('收起后大纲树消失', await page.locator('div.w-\\[150px\\]').count() === 0);
  check('展开按钮出现', await page.getByTitle('展开文档大纲').count() > 0);
  // 再展开
  await page.getByTitle('展开文档大纲').click();
  await page.waitForTimeout(300);
  check('再展开大纲恢复', await page.locator('div.w-\\[150px\\]').count() > 0);
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
