import { chromium } from 'file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs';

const browser = await chromium.launch({ executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message));
const results = [];
const check = (name, cond, extra = '') => results.push(`${cond ? 'PASS' : 'FAIL'} ${name}${extra ? ' | ' + extra : ''}`);

try {
  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
  if (await page.locator('input[type=password]').count()) {
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill('admin');
    await page.getByRole('button', { name: '登录' }).click();
    await page.waitForTimeout(2000);
  }
  check('登录跳离 login', !page.url().includes('/login'), 'url=' + page.url());
  const body = await page.locator('body').innerText();
  console.log('BODY_AFTER_LOGIN=' + body.slice(0, 500).replace(/\n/g, ' | '));
  console.log('LINKS=' + JSON.stringify(await page.locator('a').evaluateAll(els => els.map(e => ({ href: e.getAttribute('href'), text: e.innerText.slice(0,30) })))));
  console.log('BUTTONS=' + JSON.stringify((await page.locator('button').allInnerTexts()).slice(0,30)));

  // 直接拿 /books/{id} 链接进工作台
  const links = await page.locator('a[href]').evaluateAll(els => els.map(e => e.getAttribute('href')));
  const bookHref = links.find(h => h && h.startsWith('/books/'));
  console.log('BOOK_HREF=' + bookHref);
  if (bookHref) {
    await page.goto('http://127.0.0.1:5173' + bookHref, { waitUntil: 'networkidle' });
    await page.waitForTimeout(1500);
  }
  const hasEditor = await page.locator('textarea').count();
  check('进入工作台有 textarea', hasEditor > 0, 'url=' + page.url());

  if (hasEditor) {
    const beforeText = await page.locator('textarea').inputValue();
    const btn = page.getByRole('button', { name: '续写本章' });
    check('续写本章按钮存在', await btn.count() > 0);
    await btn.first().click();
    await page.waitForTimeout(500);
    check('续写面板出现', await page.getByText('定向续写 · 第', { exact: false }).count() > 0);
    const intents = ['继续','过渡','对白','描写','内心','冲突'];
    let n = 0; for (const it of intents) if (await page.getByRole('button', { name: it, exact: true }).count()) n++;
    check('6 意图胶囊齐全', n === 6, `${n}/6`);
    const conflict = page.getByRole('button', { name: '冲突', exact: true });
    if (await conflict.count()) await conflict.click();
    const genBtn = page.getByRole('button', { name: /生成.*候选/ });
    check('生成按钮存在', await genBtn.count() > 0);
    await genBtn.first().click();
    let candCount = 0;
    for (let i = 0; i < 50; i++) { await page.waitForTimeout(2000); candCount = await page.locator('input[name="continue-cand"]').count(); if (candCount >= 2) break; }
    check('返回 2-3 候选', candCount >= 2 && candCount <= 3, `候选=${candCount}`);
    if (candCount === 0) {
      const panelText = await page.locator('body').innerText();
      const errLine = panelText.split('\n').filter(l => /失败|不足|异常|error|重试|AI 返回/gi.test(l));
      console.log('PANEL_ERR_LINES=' + JSON.stringify(errLine.slice(0,5)));
      console.log('GEN_BUTTON_NOW=' + await page.getByRole('button', { name: /生成.*候选|生成中/ }).first().innerText().catch(()=>'N/A'));
    }
    const insertBtn = page.getByRole('button', { name: '插入选中到正文' });
    if (candCount > 0) {
      check('插入按钮可用', !(await insertBtn.isDisabled()));
      await insertBtn.click();
      await page.waitForTimeout(500);
      const after = await page.locator('textarea').inputValue();
      check('正文变长（插入成功，未落盘）', after.length > beforeText.length, `${beforeText.length}→${after.length}`);
    }
  }
  check('无 JS 错误', errors.length === 0, errors.slice(0,3).join(' || '));
} catch (e) { results.push('FAIL 异常: ' + (e.stack || e.message)); }

console.log('\n===== RESULTS =====');
console.log(results.join('\n'));
console.log('SUMMARY: ' + results.filter(r => r.startsWith('PASS')).length + '/' + results.length + ' PASS');
await browser.close();
