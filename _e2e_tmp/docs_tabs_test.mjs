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

  // 文档 tab（左栏 tab 名"文档"）
  await page.getByRole('button', { name: '文档', exact: true }).click();
  await page.waitForTimeout(600);
  // DocsPanel 分组树的叶子：点两个（正文第1章 + 时间线）——用 button 里含 001- / 时间线
  const leaves = page.locator('button').filter({ hasText: /001-第1章|时间线|孙茂/ });
  const n = await leaves.count();
  check('文档树叶子可点', n >= 2, `count=${n}`);
  console.log('LEAVES=' + JSON.stringify(await leaves.allInnerTexts()));
  if (n >= 2) {
    await leaves.nth(0).click();
    await page.waitForTimeout(500);
    check('开第一个 tab', await page.getByTitle('关闭全部').count() > 0);
    console.log('AFTER1_CLOSEBTNS=' + await page.locator('button[aria-label^="关闭 "]').count());
    await leaves.nth(1).click();
    await page.waitForTimeout(500);
    console.log('AFTER2_CLOSEBTNS=' + await page.locator('button[aria-label^="关闭 "]').count());
    console.log('TABBAR=' + (await page.locator('body').innerText()).slice(-250).replace(/\n/g,'|'));
  }
  // tab 栏：数关闭按钮（每个 tab 一个 aria-label="关闭 XXX" + 关闭全部）
  const closeBtns = page.locator('button[aria-label^="关闭 "]');
  check('多开 tab 出现2个', await closeBtns.count() >= 2, `count=${await closeBtns.count()}`);
  // 关闭一个
  if (await closeBtns.count() >= 2) {
    await closeBtns.first().click();
    await page.waitForTimeout(300);
    check('×关闭一个 tab', await closeBtns.count() === 1, `left=${await closeBtns.count()}`);
  }
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
