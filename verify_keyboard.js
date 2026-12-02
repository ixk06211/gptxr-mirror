/* 模拟真人键盘输入，验证登录层在真实交互下的可用性 */
const fs = require('fs');
const { chromium } = require('playwright-core');
const ACCT = JSON.parse(fs.readFileSync('C:/Users/Administrator/WorkBuddy/2026-12-03-02-54-14/standalone/verify_account.json', 'utf8')).data[0];
const CHROME = 'C:/Users/Administrator/AppData/Local/Google/Chrome/Application/chrome.exe';
const BASE = process.env.VERIFY_BASE || 'http://127.0.0.1:9100';

async function run(n) {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 820 } });
  const page = await ctx.newPage();
  await page.goto(BASE + '/list/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(5000);  // 等前端初始化完全稳定

  await page.locator('#__sl_account__').click();
  await page.keyboard.type(ACCT.account, { delay: 20 });
  await page.locator('#__sl_password__').click();
  await page.keyboard.type(ACCT.password, { delay: 20 });
  const typed = await page.evaluate(() => ({
    a: (document.querySelector('#__sl_account__') || {}).value,
    p: (document.querySelector('#__sl_password__') || {}).value
  }));
  await page.locator('#__sl_btn__').click();
  await page.waitForTimeout(2800);
  const after = await page.evaluate(() => ({
    token: (localStorage.getItem('admin.net:gpt-token') || '').length,
    overlay: !!document.getElementById('__standalone_login_overlay__'),
    err: (document.querySelector('#__sl_err__') || {}).textContent || ''
  }));
  const ok = typed.a === ACCT.account && typed.p === ACCT.password && after.token > 60 && !after.overlay;
  console.log('KEYBOARD RUN ' + n + ' ' + (ok ? 'PASS' : 'FAIL') + ' ' + JSON.stringify({ typed, after }));
  await browser.close();
  return ok;
}

(async () => {
  let all = true;
  for (let i = 1; i <= 3; i++) all = (await run(i)) && all;
  console.log(all ? '=== KEYBOARD ALL PASS ===' : '=== KEYBOARD FAIL ===');
  process.exit(all ? 0 : 1);
})().catch(e => { console.error('FAIL', e.stack); process.exit(2); });
