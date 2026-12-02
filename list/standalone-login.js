/*
 * 独立站点 · 账号密码登录层
 * ------------------------------------------------------------
 * 本站不沿用原站的登录方式（注册 / 邮箱验证码 / 手机号验证码 /
 * 微信第三方 / 忘记密码 / 登录链接）。
 * 唯一登录方式：管理软件 SiteAdmin.exe 生成的「账号 + 密码」。
 *
 * 工作方式：
 *  1. 检查前端令牌 admin.net:gpt-token 是否存在且有效
 *  2. 未登录时用全屏层接管页面，屏蔽原登录界面的一切交互
 *  3. 提交账号密码到 /GptService/api/SysAuth/Login
 *  4. 成功后按原站存储格式写回令牌并刷新，交还给主站
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'admin.net:gpt-token';
  var OVERLAY_ID = '__standalone_login_overlay__';
  var ACTIVE_CLASS = 'standalone-login-active';
  var LOGIN_API = window.__STANDALONE_API_ORIGIN__+'/GptService/api/SysAuth/Login';
  var SITE_INFO_API = window.__STANDALONE_API_ORIGIN__+'/_site/info';

  var overlay = null;
  var titleEl = null;
  var submitting = false;
  /* 输入框值在模块级保存，overlay 因重载竞态重建时自动恢复 */
  var savedAccount = '';
  var savedPassword = '';
  /* 登录成功重载后给前端初始化留的宽限期，避免令牌短暂缺失导致登录层闪回 */
  var graceUntil = 0;

  /* ---------- 令牌读取与校验 ---------- */
  function readToken() {
    try {
      var raw = localStorage.getItem(TOKEN_KEY);
      if (!raw) return '';
      var v = JSON.parse(raw);
      if (typeof v === 'string') return v;
      if (v && typeof v === 'object') return v.accessToken || v.token || '';
      return '';
    } catch (e) {
      return '';
    }
  }

  function tokenValid(t) {
    if (!t || t.split('.').length !== 3) return false;
    try {
      var seg = t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
      var bin = atob(seg);
      var bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      var payload = JSON.parse(new TextDecoder('utf-8').decode(bytes));
      if (payload.exp && payload.exp * 1000 <= Date.now() + 5000) return false;
      return true;
    } catch (e) {
      return false;
    }
  }

  /* ---------- 样式 ---------- */
  function injectStyle() {
    if (document.getElementById('__standalone_login_style__')) return;
    var s = document.createElement('style');
    s.id = '__standalone_login_style__';
    s.textContent = [
      'html.' + ACTIVE_CLASS + ' body{overflow:hidden !important}',
      /* 隐藏原站全部 DOM（含 teleport 到 body 的登录弹窗），彻底夺回键盘焦点 */
      'html.' + ACTIVE_CLASS + ' body > *:not(#' + OVERLAY_ID + '){display:none !important}',
      'html.' + ACTIVE_CLASS + ' #app{pointer-events:none !important;user-select:none !important}',
      /* 原站登录方式相关入口一律隐藏，避免视觉上残留 */
      'html.' + ACTIVE_CLASS + ' .login-content-main-left-register,',
      'html.' + ACTIVE_CLASS + ' [class*="register"],',
      'html.' + ACTIVE_CLASS + ' [class*="forget"],',
      'html.' + ACTIVE_CLASS + ' [class*="captcha"],',
      'html.' + ACTIVE_CLASS + ' [class*="weixin"],',
      'html.' + ACTIVE_CLASS + ' [class*="scan"]{display:none !important}',
      '#' + OVERLAY_ID + '{position:fixed;inset:0;z-index:2147483647;display:flex;align-items:center;justify-content:center;',
      'background:linear-gradient(135deg,#eef6f4 0%,#f7f9fc 55%,#eaf2fb 100%);font-family:"Microsoft YaHei",system-ui,-apple-system,sans-serif}',
      '#' + OVERLAY_ID + ' .sl-card{width:400px;max-width:calc(100vw - 32px);background:#fff;border:1px solid #e3e9ef;',
      'border-radius:16px;padding:34px 32px 28px;box-shadow:0 18px 60px rgba(20,50,60,.14)}',
      '#' + OVERLAY_ID + ' .sl-logo{width:48px;height:48px;border-radius:14px;background:#009688;color:#fff;',
      'display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:700;margin-bottom:18px}',
      '#' + OVERLAY_ID + ' h1{font-size:21px;margin:0 0 6px;color:#1b2733;font-weight:700}',
      '#' + OVERLAY_ID + ' .sl-sub{font-size:13px;color:#6c7a89;line-height:1.7;margin:0 0 24px}',
      '#' + OVERLAY_ID + ' form{margin:0}',
      '#' + OVERLAY_ID + ' label{display:block;font-size:13px;font-weight:600;color:#33414f;margin:14px 0 6px}',
      '#' + OVERLAY_ID + ' input{width:100%;box-sizing:border-box;padding:11px 13px;border:1px solid #d6dde6;',
      'border-radius:9px;font-size:14px;outline:none;transition:border-color .15s,box-shadow .15s}',
      '#' + OVERLAY_ID + ' input:focus{border-color:#009688;box-shadow:0 0 0 3px rgba(0,150,136,.12)}',
      '#' + OVERLAY_ID + ' .sl-btn{width:100%;margin-top:22px;padding:12px;border:0;border-radius:9px;',
      'background:#009688;color:#fff;font-size:15px;font-weight:700;cursor:pointer;letter-spacing:2px}',
      '#' + OVERLAY_ID + ' .sl-btn:hover{background:#008577}',
      '#' + OVERLAY_ID + ' .sl-btn:disabled{background:#9cc9c3;cursor:not-allowed}',
      '#' + OVERLAY_ID + ' .sl-err{min-height:20px;margin-top:12px;font-size:13px;color:#c0392b;text-align:center}',
      '#' + OVERLAY_ID + ' .sl-foot{margin-top:22px;padding-top:16px;border-top:1px solid #eef1f5;',
      'font-size:12px;color:#8a97a5;line-height:1.7;text-align:center}',
      '#' + OVERLAY_ID + ' .sl-badge{display:inline-block;padding:2px 9px;border-radius:99px;',
      'background:#e8f5f2;color:#008577;font-size:11px;font-weight:600;margin-bottom:10px}'
    ].join('');
    (document.head || document.documentElement).appendChild(s);
  }

  /* ---------- 登录层 ---------- */
  function buildOverlay() {
    var box = document.createElement('div');
    box.id = OVERLAY_ID;
    box.innerHTML = [
      '<div class="sl-card">',
      '  <div class="sl-logo">账</div>',
      '  <div class="sl-badge">账号密码登录</div>',
      '  <h1 id="__sl_title__">站点登录</h1>',
      '  <p class="sl-sub">请输入管理软件生成的账号与密码。<br>本站不开放注册、验证码、找回密码或第三方登录。</p>',
      '  <form id="__sl_form__" autocomplete="off" novalidate>',
      '  <label for="__sl_account__">账号</label>',
      '  <input id="__sl_account__" type="text" autocomplete="username" spellcheck="false" placeholder="请输入账号">',
      '  <label for="__sl_password__">密码</label>',
      '  <input id="__sl_password__" type="password" autocomplete="off" spellcheck="false" placeholder="请输入密码">',
      '  <button class="sl-btn" id="__sl_btn__" type="submit">登 录</button>',
      '  </form>',
      '  <div class="sl-err" id="__sl_err__"></div>',
      '  <div class="sl-foot">账号与密码由管理员通过管理软件统一生成发放<br>如无账号或忘记密码，请联系管理员</div>',
      '</div>'
    ].join('');
    return box;
  }

  function setError(msg) {
    var e = document.querySelector('#__sl_err__');
    if (e) e.textContent = msg || '';
  }

  function setBusy(busy) {
    submitting = busy;
    var b = document.querySelector('#__sl_btn__');
    if (b) {
      b.disabled = busy;
      b.textContent = busy ? '登录中…' : '登 录';
    }
  }

  async function doLogin() {
    if (submitting) return;
    /* 实时从 DOM 取值：overlay 若在重载竞态中重建，闭包引用会失效 */
    var aEl = document.querySelector('#__sl_account__');
    var pEl = document.querySelector('#__sl_password__');
    if (!aEl || !pEl) return;
    /* 浏览器可能在初始化阶段清空密码框，用模块级保存值兜底 */
    var account = ((aEl.value || '') || savedAccount).trim();
    var password = (pEl.value || '') || savedPassword;
    savedAccount = account;
    savedPassword = password;
    if (!account || !password) {
      setError('请输入账号和密码');
      return;
    }
    setBusy(true);
    setError('');
    try {
      var resp = await fetch(LOGIN_API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ account: account, password: password, tenantId: 1300000000001 })
      });
      var data = await resp.json();
      var token = data.accessToken ||
        (data.result && (data.result.accessToken || data.result.token)) ||
        (data.data && (data.data.accessToken || data.data.token)) || '';
      var ok = (data.code === 200 || data.type === 'success' || data.success === true) && !!token;
      if (!ok) {
        setError(data.message || '账号或密码错误，或账号已过期 / 停用');
        setBusy(false);
        return;
      }
      localStorage.setItem(TOKEN_KEY, JSON.stringify(token));
      savedPassword = '';
      try { sessionStorage.setItem('__standalone_just_logged_in__', '1'); } catch (e) { /* ignore */ }
      try {
        if (location.hash && /login|register|reg/i.test(location.hash)) location.hash = '#/';
      } catch (e) { /* ignore */ }
      location.reload();
    } catch (e) {
      setError('无法连接站点服务器：' + (e && e.message ? e.message : e));
      setBusy(false);
    }
  }

  /* ---- 常驻屏蔽：原站登录/注册/验证码/第三方弹窗一律不显示 ---- */
  var LEGACY_MARKERS = [
    '注册/忘记密码', '电子邮箱登录', '获取验证码', '手机号登录',
    '用户注册', '扫码登录', '用户名登录', '第三方登录'
  ];

  function hideLegacyLoginUI() {
    if (!document.body) return;
    var nodes = document.body.querySelectorAll('div, section, form, aside');
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (overlay && overlay.contains(el)) continue;
      if (el.children.length > 30) continue;
      var txt = el.textContent || '';
      if (!txt || txt.length > 500) continue;
      var hit = false;
      for (var j = 0; j < LEGACY_MARKERS.length; j++) {
        if (txt.indexOf(LEGACY_MARKERS[j]) >= 0) { hit = true; break; }
      }
      if (!hit) continue;
      /* 向上找到 teleport 到 body 的弹窗根容器，整体隐藏 */
      var root = el;
      while (root.parentElement && root.parentElement !== document.body &&
             !(overlay && overlay.contains(root.parentElement))) {
        root = root.parentElement;
        if (root.id === 'app') break;
      }
      if (root !== document.body && root.id !== 'app' &&
          !(overlay && overlay.contains(root))) {
        root.style.setProperty('display', 'none', 'important');
      }
    }
    /* 原站顶栏「登录」按钮：点击只会调起已被屏蔽的登录框，一并隐藏 */
    var btns = document.body.querySelectorAll('button, a');
    for (var k = 0; k < btns.length; k++) {
      var b = btns[k];
      if (overlay && overlay.contains(b)) continue;
      if ((b.innerText || '').trim() === '登录') {
        b.style.setProperty('display', 'none', 'important');
      }
    }
  }

  var lastFocusId = '';

  function setOthersInert(on) {
    if (!document.body) return;
    Array.from(document.body.children).forEach(function (el) {
      if (el === overlay || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') return;
      try { el.inert = on; } catch (e) { /* ignore */ }
    });
  }

  function refocus() {
    if (!overlay || overlay.style.display === 'none') return;
    var t = document.getElementById(lastFocusId) || document.querySelector('#__sl_account__');
    if (t) t.focus();
  }

  function showOverlay() {
    /* 复用同一个 DOM：只切换显隐，绝不销毁重建，避免输入焦点与已填值丢失 */
    if (overlay) {
      overlay.style.display = 'flex';
      document.documentElement.classList.add(ACTIVE_CLASS);
      setOthersInert(true);
      return;
    }
    injectStyle();
    overlay = buildOverlay();
    (document.body || document.documentElement).appendChild(overlay);
    document.documentElement.classList.add(ACTIVE_CLASS);
    setOthersInert(true);

    titleEl = overlay.querySelector('#__sl_title__');
    var aEl = overlay.querySelector('#__sl_account__');
    var pEl = overlay.querySelector('#__sl_password__');
    /* overlay 重建时恢复用户已输入的内容 */
    if (savedAccount) aEl.value = savedAccount;
    if (savedPassword) pEl.value = savedPassword;

    /* 由表单提交驱动，Enter 与按钮点击走同一条路径 */
    overlay.querySelector('#__sl_form__').addEventListener('submit', function (ev) {
      ev.preventDefault();
      doLogin();
    });
    setTimeout(function () {
      var a = document.querySelector('#__sl_account__');
      if (a) a.focus();
    }, 60);

    /* 拉取站点名称，失败不影响登录 */
    fetch(SITE_INFO_API).then(function (r) { return r.json(); }).then(function (d) {
      var name = d && d.data && d.data.site_name;
      if (name && titleEl) titleEl.textContent = name;
    }).catch(function () { /* ignore */ });
  }

  function hideOverlay() {
    if (!overlay) return;
    overlay.style.display = 'none';
    document.documentElement.classList.remove(ACTIVE_CLASS);
    setOthersInert(false);
  }

  /* 文档级捕获：overlay 无论重建多少次，输入值都能稳定保存 */
  function onInputCapture(ev) {
    var el = ev.target;
    if (!el || !el.id || !el.value) return;
    if (el.id === '__sl_account__') savedAccount = el.value;
    if (el.id === '__sl_password__') savedPassword = el.value;
  }

  function check() {
    hideLegacyLoginUI();
    if (tokenValid(readToken())) { hideOverlay(); return; }
    /* 登录成功重载后，前端初始化期间令牌可能短暂不可见，给 2.5 秒宽限 */
    if (Date.now() < graceUntil) return;
    showOverlay();
  }

  function boot() {
    var justLoggedIn = false;
    try {
      justLoggedIn = sessionStorage.getItem('__standalone_just_logged_in__') === '1';
      if (justLoggedIn) sessionStorage.removeItem('__standalone_just_logged_in__');
    } catch (e) { /* ignore */ }
    if (justLoggedIn) graceUntil = Date.now() + 2500;
    document.addEventListener('input', onInputCapture, true);
    /* 原站登录弹窗可能延迟生成，DOM 变化时即时屏蔽 */
    try {
      new MutationObserver(function () { hideLegacyLoginUI(); })
        .observe(document.documentElement, { childList: true, subtree: true });
    } catch (e) { /* ignore */ }
    /* 原站弹窗会抢焦点，捕获阶段把焦点锁回登录层 */
    document.addEventListener('focusin', function (ev) {
      if (!overlay || overlay.style.display === 'none') return;
      if (overlay.contains(ev.target)) {
        lastFocusId = ev.target.id || '';
        return;
      }
      refocus();
    }, true);
    check();
    setInterval(check, 1200);
    window.addEventListener('storage', check);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) check();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
