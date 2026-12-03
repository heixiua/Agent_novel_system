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
await page.getByRole('button', { name: '设定', exact: true }).click();
await page.waitForTimeout(400);
console.log('TITLES=' + JSON.stringify(await page.locator('button[title]').evaluateAll(els => els.map(e => e.getAttribute('title')))));
const add = page.locator('button[title="新建"]');
console.log('ADD_COUNT=' + await add.count());
for (let i = 0; i < await add.count(); i++) {
  const b = add.nth(i);
  const box = await b.boundingBox();
  console.log(`ADD${i} box=` + JSON.stringify(box));
}
// 点每个 title=新建 看菜单
for (let i = 0; i < await add.count(); i++) {
  await add.nth(i).click();
  await page.waitForTimeout(300);
  const body = await page.locator('body').innerText();
  const hasMenu = body.includes('新建悬念') || body.includes('新建设定');
  console.log(`AFTER_CLICK${i} menu=${hasMenu} tail=` + body.slice(-150).replace(/\n/g,'|'));
  await page.keyboard.press('Escape');
}
await browser.close();
