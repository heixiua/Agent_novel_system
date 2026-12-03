import { chromium } from 'file:///D:/AI%20agent%20cache/dsh/profiles/desktop/node_modules/playwright/index.mjs';
const browser = await chromium.launch({ executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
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
console.log('URL=' + page.url());
console.log('TABS=' + JSON.stringify(await page.locator('[role=tab]').allInnerTexts()));
const allBtns = await page.locator('button').evaluateAll(els => els.map(e => ({t:(e.innerText||'').trim().slice(0,20), title:e.getAttribute('title')})).filter(x=>x.t||x.title).slice(0,60));
console.log('BUTTONS=' + JSON.stringify(allBtns));
console.log('BODY_TAIL=' + (await page.locator('body').innerText()).slice(-300).replace(/\n/g,' | '));
await browser.close();
