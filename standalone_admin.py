#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立站点管理 EXE

双击后在本机启动 127.0.0.1:8767 管理页面并打开浏览器。
可远程连接独立站点服务器，完成：
  - 管理员登录
  - 批量生成账号密码（密码只在生成时显示一次）
  - 查看 / 删除账号，调整时长与状态
  - 更换上游 API 地址 / Key / 模型 / 站点名称

凭证只保存在 EXE 进程内存，不写入浏览器、不落盘。
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import threading
import traceback
import urllib.error
import urllib.request
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if getattr(sys, "frozen", False):
    HERE = Path(sys.executable).resolve().parent
else:
    HERE = Path(__file__).resolve().parent
LOG = HERE / "standalone_admin.log"
SESSIONS: dict[str, dict[str, str]] = {}
LOCK = threading.Lock()


def log(msg: str) -> None:
    line = "[admin] " + msg
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def remote_call(base: str, path: str, method: str = "GET",
                payload: dict[str, Any] | None = None,
                token: str | None = None) -> tuple[int, Any]:
    url = base.rstrip("/") + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            return e.code, {"success": False, "message": raw[:300]}
    except Exception as e:
        return 0, {"success": False, "message": "无法连接服务器: %s" % e}


def validate_base(base: str) -> str:
    base = base.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ValueError("服务器地址必须以 http:// 或 https:// 开头")
    return base


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>独立站点管理</title>
<style>
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;font:14px/1.6 "Microsoft YaHei",system-ui,sans-serif;background:#f4f6fa;color:#1f2430}
.wrap{max-width:1000px;margin:28px auto;padding:0 16px}.card{background:#fff;border:1px solid #e3e7ef;border-radius:12px;padding:22px;margin-bottom:16px;box-shadow:0 4px 18px rgba(20,30,60,.06)}
h1{font-size:22px;margin:0 0 6px}h2{font-size:16px;margin:0 0 14px}.sub{color:#788296;font-size:13px;margin-bottom:18px}
label{display:block;font-size:13px;font-weight:600;margin:10px 0 5px}input,select{width:100%;padding:9px 11px;border:1px solid #d5dae6;border-radius:8px;font-size:14px}
button{border:0;border-radius:8px;padding:9px 16px;font-size:14px;font-weight:600;cursor:pointer;background:#2f6fed;color:#fff}button.sec{background:#eef2fb;color:#2f6fed}button.danger{background:#fdecec;color:#b52d20}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.msg{margin-top:12px;font-size:13px;padding:9px 11px;border-radius:8px;display:none}.msg.ok{display:block;background:#eaf8ee;color:#1e7b3c}.msg.err{display:block;background:#fdecec;color:#b52d20}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{border-bottom:1px solid #edf0f5;padding:8px;text-align:left}pre{background:#f7f8fc;padding:12px;border-radius:8px;font-size:12px;overflow:auto;max-height:280px}
#panel{display:none}.pill{display:inline-block;padding:3px 9px;border-radius:99px;background:#eef2fb;color:#2f6fed;font-size:12px}
</style></head><body><div class="wrap">
<div class="card"><h1>站点管理 <span class="pill">EXE</span></h1><div class="sub">账号密码由本软件生成并分发；站点登录页只接受账号密码，不开放注册</div>
<label>服务器地址</label><input id="remote" value="http://127.0.0.1:9000">
<div class="grid"><div><label>管理员账号</label><input id="user" value="admin"></div><div><label>管理员密码</label><input id="pass" type="password"></div></div>
<div class="row"><button onclick="login()">登录</button><button class="sec" onclick="loadAll()">刷新数据</button></div><div id="lmsg" class="msg"></div></div>
<div class="card" id="panel">
<h2>生成账号密码</h2>
<div class="sub">留空「账号域名」即生成纯账号（如 user123456）；填写则生成 user123456@域名。用户在站点登录页直接输入此账号与密码。</div>
<div class="grid">
<div><label>账号前缀</label><input id="prefix" value="user"></div><div><label>账号域名（可留空）</label><input id="domain" placeholder="留空生成纯账号"></div><div><label>生成数量</label><input id="count" type="number" value="10"></div>
<div><label>密码长度</label><input id="plen" type="number" value="12"></div><div><label>有效分钟数</label><input id="quota" type="number" value="1440"></div>
<div><label>有效天数</label><input id="days" type="number" value="30"></div></div>
<div class="row"><button onclick="generate()">生成账号密码</button></div><pre id="genOut">生成结果会显示在这里，请立即复制保存（密码只显示一次）。</pre><div id="gmsg" class="msg"></div>
<h2 style="margin-top:22px">账号列表</h2><table><thead><tr><th>账号</th><th>时长/分</th><th>到期</th><th>状态</th><th>操作</th></tr></thead><tbody id="acctBody"></tbody></table>
<h2 style="margin-top:22px">API 配置</h2><div class="grid"><div><label>上游 API 地址</label><input id="upstream_base"></div><div><label>模型</label><input id="model"></div></div>
<label>API Key（留空保持原值）</label><input id="upstream_key" type="password">
<div class="grid"><div><label>站点名称</label><input id="site_name"></div><div><label>默认时长/分</label><input id="default_quota_minutes" type="number"></div></div>
<div class="row"><button onclick="saveCfg()">保存配置</button></div><div id="cmsg" class="msg"></div>
<pre id="status">状态：未加载</pre></div></div>
<script>
let T='';
function show(id,t,ok){const e=document.getElementById(id);e.textContent=t;e.className='msg '+(ok?'ok':'err')}
async function api(p,m,b){const r=await fetch(p,{method:m||'GET',headers:{'Content-Type':'application/json'},body:b?JSON.stringify(b):undefined});return await r.json()}
async function login(){const body={remote:document.getElementById('remote').value,username:document.getElementById('user').value,password:document.getElementById('pass').value};
 const r=await api('/login','POST',body);show('lmsg',r.message||(r.success?'登录成功':'登录失败'),!!r.success);
 if(r.success){document.getElementById('panel').style.display='block';loadAll()}}
async function loadAll(){const c=await api('/config');if(!c.success){show('lmsg',c.message||'读取失败',false);return}const d=c.data||{};
 for(const k of ['upstream_base','model','site_name','default_quota_minutes'])document.getElementById(k).value=d[k]||'';
 document.getElementById('domain').value=d.account_domain||'';
 document.getElementById('upstream_key').placeholder=d.upstream_key_masked?'当前: '+d.upstream_key_masked:'sk-...';
 const a=await api('/accounts');const rows=(a.data||[]).map(x=>`<tr><td>${x.account}</td><td>${x.quota_minutes}</td><td>${x.expire_at?new Date(x.expire_at*1000).toLocaleString():'-'}</td><td>${x.enabled?'启用':'停用'}</td><td><button class="danger" onclick="delAcct('${x.account}')">删除</button></td></tr>`).join('');
 document.getElementById('acctBody').innerHTML=rows||'<tr><td colspan="5">暂无账号</td></tr>';
 const s=await api('/status');document.getElementById('status').textContent=JSON.stringify(s.data||s,null,2)}
async function generate(){const b={prefix:document.getElementById('prefix').value,domain:document.getElementById('domain').value,count:+document.getElementById('count').value,password_length:+document.getElementById('plen').value,quota_minutes:+document.getElementById('quota').value,valid_days:+document.getElementById('days').value};
 const r=await api('/generate','POST',b);show('gmsg',r.message||'',!!r.success);if(r.success){document.getElementById('genOut').textContent=(r.data||[]).map(x=>`${x.account}\t${x.password}\t${x.quota_minutes}分钟\t${new Date(x.expire_at*1000).toLocaleDateString()}`).join('\n');loadAll()}}
async function delAcct(a){if(!confirm('删除账号 '+a+'?'))return;const r=await api('/delete','POST',{account:a});show('gmsg',r.message||'',!!r.success);loadAll()}
async function saveCfg(){const b={upstream_base:document.getElementById('upstream_base').value,model:document.getElementById('model').value,site_name:document.getElementById('site_name').value,account_domain:document.getElementById('domain').value,default_quota_minutes:+document.getElementById('default_quota_minutes').value};
 const k=document.getElementById('upstream_key').value;if(k)b.upstream_key=k;
 const r=await api('/config','POST',b);show('cmsg',r.message||'',!!r.success);loadAll()}
</script></body></html>
"""


class LocalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StandaloneAdmin/2.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        log(fmt % args)

    def send_json(self, code: int, obj: Any, sid: str | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if sid:
            self.send_header("Set-Cookie", "sid=%s; Path=/; HttpOnly; SameSite=Lax" % sid)
        self.end_headers()
        self.wfile.write(body)

    def get_sid(self) -> str:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie.get("sid").value if cookie.get("sid") else ""

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if not length:
            return {}
        try:
            d = json.loads(self.rfile.read(length).decode("utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def sess(self) -> dict[str, str] | None:
        sid = self.get_sid()
        with LOCK:
            return SESSIONS.get(sid)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        sess = self.sess()
        if not sess:
            self.send_json(401, {"success": False, "message": "请先登录服务器"})
            return
        routes = {
            "/config": "/_admin/config",
            "/status": "/_admin/status",
            "/accounts": "/_admin/accounts",
        }
        if path in routes:
            code, data = remote_call(sess["remote"], routes[path], "GET", token=sess["token"])
            self.send_json(200, data)
            return
        self.send_json(404, {"success": False, "message": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/login":
            body = self.read_json()
            try:
                remote = validate_base(str(body.get("remote", "")))
            except ValueError as e:
                self.send_json(400, {"success": False, "message": str(e)})
                return
            code, data = remote_call(remote, "/_admin/login", "POST", {
                "username": str(body.get("username", "")),
                "password": str(body.get("password", "")),
            })
            if code == 200 and data.get("success"):
                sid = secrets.token_urlsafe(24)
                with LOCK:
                    SESSIONS[sid] = {"remote": remote, "token": data["token"]}
                self.send_json(200, {"success": True, "message": "登录成功"}, sid)
                log("已登录服务器: " + remote)
            else:
                self.send_json(200, {"success": False, "message": data.get("message", "登录失败")})
            return

        sess = self.sess()
        if not sess:
            self.send_json(401, {"success": False, "message": "请先登录服务器"})
            return
        if path == "/logout":
            sid = self.get_sid()
            with LOCK:
                SESSIONS.pop(sid, None)
            self.send_json(200, {"success": True, "message": "已退出"})
            return
        routes = {
            "/config": "/_admin/config",
            "/generate": "/_admin/accounts/generate",
            "/delete": "/_admin/accounts/delete",
            "/update": "/_admin/accounts/update",
        }
        if path in routes:
            body = self.read_json()
            code, data = remote_call(sess["remote"], routes[path], "POST", body, token=sess["token"])
            self.send_json(200, data)
            if data.get("success"):
                log("操作成功: " + path)
            return
        self.send_json(404, {"success": False, "message": "Not Found"})


def main() -> None:
    ap = argparse.ArgumentParser(description="独立站点管理控制台")
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), LocalHandler)
    url = "http://127.0.0.1:%d/" % args.port
    log("管理控制台已启动: " + url)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("已停止")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        LOG.write_text(traceback.format_exc(), encoding="utf-8")
        raise
