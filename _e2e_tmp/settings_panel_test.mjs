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

  const gear = page.locator('button[title="设置"]').first();
  check('设置按钮存在', await gear.count() > 0);
  await gear.click();
  await page.waitForTimeout(900);

  check('面板标题', await page.getByText('设置', { exact: true }).count() > 0);
  check('副标题说明', await page.getByText('不同身份的 agent 可以使用不同模型').count() > 0);
  for (const label of ['写手（正文/续写）', '质检（章节审查）', '研究（资料/考据）', '控制（判定/结构化）', 'AI 会话助手']) {
    check(`role ${label}`, await page.getByText(label).count() > 0);
  }
  const selects = page.locator('select');
  check('5 个模型下拉', await selects.count() >= 5, `count=${await selects.count()}`);
  // 选一个模型
  const first = selects.first();
  const opts = await first.locator('option').evaluateAll(os => os.map(o => o.value));
  check('下拉含候选模型', opts.filter(Boolean).length >= 5, `opts=${opts.length}`);
  await first.selectOption(opts[1]);
  await page.getByRole('button', { name: '保存设置' }).click();
  await page.waitForTimeout(900);
  check('保存成功提示', await page.getByText(/已保存 \d+ 项/).count() > 0);
  check('无 JS 错误', errors.length === 0, errors.slice(0, 3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
