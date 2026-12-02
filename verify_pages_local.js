/* 本地模拟 Pages 前缀，验证构建产物能加载且只显示账号密码登录层 */
const { chromium } = require('playwright-core');
const CHROME = 'C:/Users/Administrator/AppData/Local/Google/Chrome/Application/chrome.exe';
const BASE = process.env.PAGES_BASE || 'http://127.0.0.1:9400/gptxr-mirror/list/';

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 820 } });
  const page = await ctx.newPage();
  const errors = [], bad = [];
  page.on('pageerror', e => errors.push(String(e).slice(0, 200)));
  page.on('response', r => { if (r.status() >= 400) bad.push(r.status() + ' ' + r.url().slice(0, 110)); });
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForTimeout(5000);
  const state = await page.evaluate(() => {
    const ov = document.getElementById('__standalone_login_overlay__');
    return {
      origin: window.__STANDALONE_API_ORIGIN__,
      apiUrl: window.__env__ && window.__env__.VITE_API_URL,
      overlay: !!ov,
      overlayDisplay: ov ? getComputedStyle(ov).display : '',
      activeClass: document.documentElement.className,
      inputs: ov ? Array.from(ov.querySelectorAll('input')).map(i => ({ id: i.id, placeholder: i.placeholder })) : [],
      buttons: ov ? Array.from(ov.querySelectorAll('button')).map(b => b.innerText.trim()) : [],
      subText: ov ? (ov.querySelector('.sl-sub') || {}).textContent : '',
      /* 只匹配真正的入口文案；登录层自己的说明「本站不开放注册、验证码…」不算入口 */
      forbiddenText: /立即注册|没有账号|验证码登录|电子邮箱登录|注册账号|获取验证码|登录\s*\/\s*注册|忘记密码\s*\?/.test(document.body.innerText),
      title: document.title
    };
  });
  const pass = state.overlay && state.overlayDisplay !== 'none' &&
    state.inputs.length === 2 && !state.forbiddenText && errors.length === 0;
  console.log(JSON.stringify({ pass, state, errors: errors.slice(0, 8), badResponses: bad.slice(0, 8) }, null, 2));
  await page.screenshot({ path: process.env.PAGES_SHOT || 'pages_local_screen.png', fullPage: false });
  console.log(pass ? '=== LOCAL PAGES PASS ===' : '=== LOCAL PAGES FAIL ===');
  await browser.close();
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
