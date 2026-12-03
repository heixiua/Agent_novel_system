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

  // 设定 tab → 绿色＋ → 新建悬念
  await page.getByRole('button', { name: '设定', exact: true }).click();
  await page.waitForTimeout(400);
  const addBtn = page.locator('button[title="新建（设定/角色/悬念）"]');
  check('设定新建按钮存在', await addBtn.count() > 0);
  await addBtn.click();
  await page.waitForTimeout(300);
  const newSusp = page.getByText('新建悬念', { exact: true });
  check('新建悬念菜单项出现', await newSusp.count() > 0);
  await newSusp.first().click();
  await page.waitForTimeout(400);

  // 专用卡字段验证
  check('悬念专用卡标题', await page.getByText('新建悬念', { exact: true }).count() > 0);
  check('悬念阶段下拉', await page.getByText('悬念阶段').count() > 0);
  check('悬念强度滑块', await page.locator('input[type=range]').count() > 0);
  check('埋设章节输入', await page.getByText('埋设章节').count() > 0);
  check('计划回收章节输入', await page.getByText('计划回收章节').count() > 0);
  check('悬念卡怎么填按钮', await page.getByTitle('悬念卡怎么填').count() > 0);

  // 填字段 + 保存（走真实 createAsset，测试后需清理）
  const nameInput = page.getByPlaceholder('悬念名');
  await nameInput.fill('E2E测试悬念');
  await page.locator('input[type=range]').fill('4');
  const nums = page.locator('input[type=number]');
  if (await nums.count() >= 2) { await nums.nth(0).fill('2'); await nums.nth(1).fill('50'); }
  const save = page.getByRole('button', { name: '保存更改' });
  if (await save.count()) {
    await save.first().click();
    await page.waitForTimeout(300);
    const savedOrErr = (await page.locator('body').innerText()).includes('已保存');
    check('保存后提示已保存', savedOrErr);
    // 用 API 直接确认资产真落库
    const tok = await page.evaluate(() => localStorage.getItem('novel.token'));
    const list = await page.evaluate(async (t) => {
      const r = await fetch('/api/books/' + location.pathname.split('/').pop() + '/assets', { headers: { Authorization: 'Bearer ' + t } });
      return r.json();
    }, tok);
    const created = (list.assets || []).some((a) => a.name === 'E2E测试悬念' && a.kind === 'suspense');
    check('悬念资产真落库', created, `total=${(list.assets||[]).length}`);
  }
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
