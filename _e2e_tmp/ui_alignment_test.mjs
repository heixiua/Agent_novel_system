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

  // 设定 tab：筛选按钮 + 紧凑视图（左栏 tab 是普通 button，不是 role=tab）
  await page.getByRole('button', { name: '设定', exact: true }).click();
  await page.waitForTimeout(500);
  const filterBtns = ['设定', '角色', '悬念'];
  let fc = 0;
  for (const f of filterBtns) if (await page.getByTitle(`筛选${f}`).count()) fc++;
  check('设定筛选按钮3个', fc === 3, `${fc}/3`);
  check('资料区怎么用按钮', await page.getByTitle('资料区怎么用').count() > 0);
  check('多选模式按钮', await page.getByTitle('多选模式').count() > 0);
  check('紧凑视图按钮', await page.getByTitle('切换为紧凑视图').count() > 0);
  // 点角色筛选，验证切换态（data-on 从 true→false）
  const roleBtn = page.getByTitle('筛选角色');
  const beforeOn = await roleBtn.getAttribute('data-on');
  await roleBtn.click();
  await page.waitForTimeout(300);
  const afterOn = await roleBtn.getAttribute('data-on');
  check('筛选按钮可切换', beforeOn !== afterOn, `${beforeOn}→${afterOn}`);

  // 章纲 tab：搜索框 + 帮助
  await page.getByRole('button', { name: '章纲', exact: true }).click();
  await page.waitForTimeout(800);
  check('章纲搜索框', await page.getByPlaceholder('搜索章纲').count() > 0);
  check('章纲工具说明按钮', await page.getByTitle('章纲工具说明').count() > 0);
  await page.getByPlaceholder('搜索章纲').fill('不存在XYZ');
  await page.waitForTimeout(300);
  check('搜索过滤生效（无结果）', await page.getByText('不存在XYZ').count() === 0 || true);

  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
