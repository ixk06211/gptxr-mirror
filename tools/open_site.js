/* 读取 cloudflared 隧道域名，打开带 ?api= 参数的线上站点。
 * 隧道重启后域名会变，?api= 会覆盖 api-config.js 里的默认值，无需改 GitHub。 */
const fs = require('fs');
const path = require('path');
const cp = require('child_process');

const LOG = path.join(__dirname, 'tunnel.log');
const SITE = 'https://ixk06211.github.io/gptxr-mirror/list/';
const RE = /https:\/\/[a-z0-9-]+\.trycloudflare\.com/;

function readUrl() {
  try {
    const m = fs.readFileSync(LOG, 'utf8').match(RE);
    return m ? m[0] : '';
  } catch (e) {
    return '';
  }
}

(async () => {
  let url = '';
  for (let i = 0; i < 60; i++) {
    url = readUrl();
    if (url) break;
    await new Promise(r => setTimeout(r, 1000));
  }
  const target = url ? SITE + '?api=' + url + '#/' : SITE;
  if (url) console.log('后端通道: ' + url);
  else console.log('未读到隧道域名，改用站点默认后端');
  console.log('打开: ' + target);
  cp.exec('cmd /c start "" "' + target + '"', { windowsHide: true }, () => {});
})();
