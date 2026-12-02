/* 独立站点后端地址（StandaloneServer.exe 的公网地址）
 * 默认地址由 pages_deploy.py 的 PAGES_API_ORIGIN 环境变量生成。
 * 隧道换域名时无需重建，网址后加 ?api=https://新域名 即可覆盖。
 */
window.__STANDALONE_API_ORIGIN__ = 'https://kenny-dates-adrian-mainland.trycloudflare.com';
(function () {
  try {
    var q = new URLSearchParams(window.location.search).get('api');
    if (q && /^https?:\/\//.test(q)) {
      window.__STANDALONE_API_ORIGIN__ = q.replace(/\/+$/, '');
    }
  } catch (e) {}
})();
