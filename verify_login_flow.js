/*
 * 端到端验证：站点登录层只允许「EXE 生成的账号 + 密码」
 * 运行：NODE_PATH=<含 playwright-core 的 node_modules> node verify_login_flow.js
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-core');

const BASE = process.env.VERIFY_BASE || 'http://127.0.0.1:9200';
const CHROME = process.env.CHROME_PATH || 'C:/Users/Administrator/AppData/Local/Google/Chrome/Application/chrome.exe';
const HERE = __dirname;
const ACCT_FILE = path.join(HERE, 'verify_account.json');
const SHOT_LOGIN = path.join(HERE, 'login_screen.png');
const SHOT_AFTER = path.join(HERE, 'after_login.png');

function readAccount() {
  const d = JSON.parse(fs.readFileSync(ACCT_FILE, 'utf8'));
  return d.data[0];
}

(async () => {
  const ACCT = readAccount();
  const browser = await chromium.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage']
  });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 820 } });
  const page = await ctx.newPage();
  const pageErrors = [];
  page.on('pageerror', e => pageErrors.push(e.message));

  const result = {};

  /* --- 1. 未登录：应被自研登录层接管 --- */
  await page.goto(BASE + '/list/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2800);
  result.step1 = await page.evaluate(() => {
    const ov = document.getElementById('__standalone_login_overlay__');
    const app = document.getElementById('app');
    return {
      overlayShown: !!ov,
      overlayText: ov ? ov.innerText.replace(/\n+/g, ' | ') : '',
      siteTitle: ov && ov.querySelector('#__sl_title__') ? ov.querySelector('#__sl_title__').textContent : '',
      appPointerEvents: app ? getComputedStyle(app).pointerEvents : '',
      htmlClass: document.documentElement.className,
      hasAccountInput: !!(ov && ov.querySelector('#__sl_account__')),
      hasPasswordInput: !!(ov && ov.querySelector('#__sl_password__'))
    };
  });
  result.step1HiddenEntries = await page.evaluate(() => {
    const els = Array.from(document.querySelectorAll('[class*="register"], [class*="captcha"], [class*="weixin"], [class*="forget"]'));
    return els.slice(0, 12).map(e => ({ cls: String(e.className).slice(0, 60), display: getComputedStyle(e).display }));
  });
  /* 登录页截图放到独立干净 context：截图会清空脚本填入的 input 值，不能在主验证页做 */

  /* --- 2. 用 EXE 生成的账号密码登录 --- */
  /* 一次同步 evaluate 完成「填值 + 提交」，规避测试工具与浏览器自动填充/重载的竞态 */
  const filled = await page.evaluate(({ account, password }) => {
    const a = document.querySelector('#__sl_account__');
    const p = document.querySelector('#__sl_password__');
    const f = document.querySelector('#__sl_form__');
    if (!a || !p || !f) return { ok: false, reason: 'missing elements' };
    const set = (el, v) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };
    set(a, account);
    set(p, password);
    f.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    return { ok: true, a: a.value, p: p.value };
  }, { account: ACCT.account, password: ACCT.password });
  console.log('DEBUG_FILLED', JSON.stringify(filled));
  await page.waitForTimeout(800);
  console.log('DEBUG_800MS', JSON.stringify(await page.evaluate(() => ({
    err: (document.querySelector('#__sl_err__') || {}).textContent,
    tok: (localStorage.getItem('admin.net:gpt-token') || '').length,
    overlay: !!document.getElementById('__standalone_login_overlay__'),
    url: location.href
  }))));
  await page.waitForTimeout(2700);
  result.step2 = await page.evaluate(() => {
    const ov = document.getElementById('__standalone_login_overlay__');
    const raw = localStorage.getItem('admin.net:gpt-token') || '';
    return {
      overlayShown: !!ov,
      tokenStored: raw.length > 60,
      tokenPreview: raw.slice(0, 46),
      url: location.href,
      body: document.body.innerText.slice(0, 260).replace(/\n+/g, ' | ')
    };
  });
  await page.screenshot({ path: SHOT_AFTER });

  /* --- 3. 原站其它登录/注册方式应全部 403 --- */
  result.step3Denied = await page.evaluate(async () => {
    const paths = [
      '/GptService/api/sysAuth/userRegistration',
      '/GptService/api/sysAuth/captcha',
      '/GptService/api/sysAuth/loginPhone',
      '/GptService/api/GptAuth/GetTokenByEmail',
      '/GptService/api/GptAuth/GetTokenByLoginId'
    ];
    const out = [];
    for (const p of paths) {
      try {
        const r = await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        out.push({ path: p, status: r.status });
      } catch (e) { out.push({ path: p, status: 'ERR ' + e.message }); }
    }
    return out;
  });

  /* --- 4. 令牌清除后应重新要求登录 --- */
  await page.evaluate(() => localStorage.removeItem('admin.net:gpt-token'));
  await page.waitForTimeout(1800);
  result.step4 = await page.evaluate(() => ({
    overlayShownAgain: !!document.getElementById('__standalone_login_overlay__')
  }));

  /* --- 5. 错误密码应给出明确提示，且不写入令牌 --- */
  if (result.step4.overlayShownAgain) {
    await page.evaluate(({ account, password }) => {
      const a = document.querySelector('#__sl_account__');
      const p = document.querySelector('#__sl_password__');
      const f = document.querySelector('#__sl_form__');
      if (!a || !p || !f) return;
      const set = (el, v) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setter.call(el, v);
        el.dispatchEvent(new Event('input', { bubbles: true }));
      };
      set(a, account);
      set(p, password);
      f.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    }, { account: ACCT.account, password: 'DefinitelyWrong_123' });
    await page.waitForTimeout(1200);
    result.step5 = await page.evaluate(() => ({
      errorText: (document.querySelector('#__sl_err__') || {}).textContent || '',
      tokenStored: (localStorage.getItem('admin.net:gpt-token') || '').length > 60
    }));
  }

  result.pageErrors = pageErrors.slice(0, 5);
  result.account = ACCT.account;

  const pass =
    result.step1.overlayShown &&
    result.step1.hasAccountInput &&
    result.step1.hasPasswordInput &&
    result.step1.appPointerEvents === 'none' &&
    result.step2.overlayShown === false &&
    result.step2.tokenStored &&
    result.step3Denied.every(x => x.status === 403) &&
    result.step4.overlayShownAgain &&
    (!result.step5 || (!!result.step5.errorText && !result.step5.tokenStored));

  /* 登录页截图：独立 context，保证 localStorage 为空、能看到登录层 */
  try {
    const shotCtx = await browser.newContext({ viewport: { width: 1280, height: 820 } });
    const shotPage = await shotCtx.newPage();
    await shotPage.goto(BASE + '/list/', { waitUntil: 'domcontentloaded' });
    await shotPage.waitForTimeout(2500);
    await shotPage.screenshot({ path: SHOT_LOGIN });
    await shotCtx.close();
  } catch (e) {
    console.log('SHOT_WARN', e.message);
  }

  console.log(JSON.stringify(result, null, 2));
  console.log(pass ? '=== VERIFY PASS ===' : '=== VERIFY FAIL ===');
  await browser.close();
  process.exit(pass ? 0 : 1);
})().catch(e => { console.error('FAIL', e.stack || e.message); process.exit(2); });
