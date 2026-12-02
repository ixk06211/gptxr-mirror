#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立站点服务器（纯 Python 标准库）

- 克隆前端静态站点：/list/
- 本地账号库：账号由管理员生成，用户不能自助注册
- 兼容原站前端的接口：/GptService/api/...
- 第三方 API 代理：/v1/chat/completions -> 可配置的 upstream_base + upstream_key
- 管理接口：/_admin/...  登录 / 配置 / 生成账号 / 管理账号

用法:
  python standalone_server.py --init-admin admin '你的密码'
  python standalone_server.py --port 9000
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "2.2.0"
START_TIME = time.time()

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent          # EXE 所在目录，放配置与数据库
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))     # 打包内资源目录
else:
    APP_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = APP_DIR

DATA_DIR = APP_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / "server_config.json"
DB_PATH = DATA_DIR / "accounts.db"
SITE_DIR = BUNDLE_DIR / "site"

CTX = ssl.create_default_context()
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length", "host",
}

DEFAULTS: dict[str, Any] = {
    "upstream_base": "https://api.nuwaapi.com/v1",
    "upstream_key": "",
    "model": "gpt-4o-mini",
    "site_name": "ChatGPT Web",
    "account_domain": "",
    "default_quota_minutes": 1440,
    "default_valid_days": 30,
}

_config: dict[str, Any] = {}
_sessions: dict[str, float] = {}
_lock = threading.Lock()


def now() -> float:
    return time.time()


def load_config() -> dict[str, Any]:
    global _config
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    for k, v in DEFAULTS.items():
        data.setdefault(k, v)
    _config = data
    return data


def save_config(data: dict[str, Any]) -> None:
    global _config
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
    _config = data


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               bytes.fromhex(salt), 200_000).hex()


def verify_password(password: str, salt: str, digest: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), digest or "")


def init_admin(username: str, password: str) -> None:
    data = load_config() or dict(DEFAULTS)
    data["admin_user"] = username
    data["admin_salt"] = secrets.token_hex(16)
    data["admin_hash"] = hash_password(password, data["admin_salt"])
    data.setdefault("jwt_secret", secrets.token_hex(32))
    save_config(data)
    init_db()
    print("管理员已初始化: %s" % username)
    print("配置文件: %s" % CONFIG_PATH)
    print("账号数据库: %s" % DB_PATH)


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            account TEXT PRIMARY KEY,
            salt TEXT NOT NULL,
            pwd_hash TEXT NOT NULL,
            quota_minutes INTEGER NOT NULL DEFAULT 0,
            expire_at REAL NOT NULL DEFAULT 0,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL
        )
        """)
        conn.commit()


def db() -> sqlite3.Connection:
    init_db()
    return sqlite3.connect(DB_PATH)


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def make_jwt(account: str, user_id: int) -> str:
    secret = _config.get("jwt_secret", "").encode("utf-8")
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "UserId": user_id,
        "Account": account,
        "AccountType": 777,
        "iat": int(now()),
        "exp": int(now()) + 86400,
        "iss": "StandaloneSite",
        "aud": "StandaloneSite",
    }
    seg1 = b64url(json.dumps(header, separators=(",", ":")).encode())
    seg2 = b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret, (seg1 + "." + seg2).encode(), hashlib.sha256).digest()
    return seg1 + "." + seg2 + "." + b64url(sig)


def parse_jwt(token: str) -> dict[str, Any] | None:
    try:
        s1, s2, s3 = token.split(".")
        secret = _config.get("jwt_secret", "").encode("utf-8")
        expect = b64url(hmac.new(secret, (s1 + "." + s2).encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expect, s3):
            return None
        pad = "=" * (-len(s2) % 4)
        payload = json.loads(base64.urlsafe_b64decode(s2 + pad).decode("utf-8"))
        if payload.get("exp", 0) < now():
            return None
        return payload
    except Exception:
        return None


def new_session() -> str:
    token = secrets.token_urlsafe(32)
    with _lock:
        for k in [k for k, v in _sessions.items() if v < now()]:
            _sessions.pop(k, None)
        _sessions[token] = now() + 3600
    return token


def valid_session(token: str) -> bool:
    with _lock:
        exp = _sessions.get(token)
    return bool(exp and exp > now())


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "*" * (len(key) - 8) + key[-4:]


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "site_name": cfg.get("site_name", ""),
        "account_domain": cfg.get("account_domain", ""),
        "upstream_base": cfg.get("upstream_base", ""),
        "upstream_key_masked": mask_key(cfg.get("upstream_key", "")),
        "model": cfg.get("model", ""),
        "default_quota_minutes": cfg.get("default_quota_minutes", 1440),
        "default_valid_days": cfg.get("default_valid_days", 30),
        "admin_user": cfg.get("admin_user", ""),
    }


def get_user(account: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT account,salt,pwd_hash,quota_minutes,expire_at,enabled,created_at "
            "FROM accounts WHERE account=?", (account,)).fetchone()
    if not row:
        return None
    keys = ("account", "salt", "pwd_hash", "quota_minutes", "expire_at", "enabled", "created_at")
    return dict(zip(keys, row))


def login_account(account: str, password: str) -> str | None:
    user = get_user(account)
    if not user or not user["enabled"]:
        return None
    if not verify_password(password, user["salt"], user["pwd_hash"]):
        return None
    if user["expire_at"] and user["expire_at"] < now():
        return None
    return make_jwt(user["account"], int(user["created_at"]))


def token_account(token: str) -> str | None:
    payload = parse_jwt(token)
    return payload.get("Account") if payload else None


def gen_password(length: int = 12) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


ADMIN_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>站点管理</title>
<style>
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;font:14px/1.6 "Microsoft YaHei",system-ui,sans-serif;background:#f4f6fa;color:#1f2430}
.wrap{max-width:960px;margin:30px auto;padding:0 16px}.card{background:#fff;border:1px solid #e3e7ef;border-radius:12px;padding:22px;margin-bottom:16px;box-shadow:0 4px 18px rgba(20,30,60,.06)}
h1{font-size:22px;margin:0 0 6px}h2{font-size:16px;margin:0 0 14px}.sub{color:#788296;font-size:13px;margin-bottom:18px}
label{display:block;font-size:13px;font-weight:600;margin:10px 0 5px}input,select{width:100%;padding:9px 11px;border:1px solid #d5dae6;border-radius:8px;font-size:14px}
button{border:0;border-radius:8px;padding:9px 16px;font-size:14px;font-weight:600;cursor:pointer;background:#2f6fed;color:#fff}button.sec{background:#eef2fb;color:#2f6fed}button.danger{background:#fdecec;color:#b52d20}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.msg{margin-top:12px;font-size:13px;padding:9px 11px;border-radius:8px;display:none}.msg.ok{display:block;background:#eaf8ee;color:#1e7b3c}.msg.err{display:block;background:#fdecec;color:#b52d20}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{border-bottom:1px solid #edf0f5;padding:8px;text-align:left}pre{background:#f7f8fc;padding:12px;border-radius:8px;font-size:12px;overflow:auto;max-height:300px}
#panel{display:none}.pill{display:inline-block;padding:3px 9px;border-radius:99px;background:#eef2fb;color:#2f6fed;font-size:12px}
</style></head><body><div class="wrap">
<div class="card"><h1>独立站点管理 <span class="pill">v2.1</span></h1><div class="sub">账号密码由本页/管理 EXE 生成；站点登录页只接受账号密码，不开放注册</div>
<div class="grid"><div><label>管理员账号</label><input id="user" value="admin"></div><div><label>管理员密码</label><input id="pass" type="password"></div></div>
<div class="row"><button onclick="login()">登录</button><button class="sec" onclick="loadAll()">刷新数据</button></div><div id="lmsg" class="msg"></div></div>
<div class="card" id="panel">
<h2>生成账号密码</h2><div class="grid">
<div><label>账号前缀</label><input id="prefix" value="user"></div><div><label>账号域名（留空生成纯账号）</label><input id="domain" placeholder="留空则账号形如 user123456"></div>
<div><label>生成数量</label><input id="count" type="number" value="10"></div><div><label>密码长度</label><input id="plen" type="number" value="12"></div>
<div><label>有效分钟数</label><input id="quota" type="number" value="1440"></div><div><label>有效天数</label><input id="days" type="number" value="30"></div></div>
<div class="row"><button onclick="generate()">生成账号密码</button></div><pre id="genOut">生成结果会显示在这里，请立即复制保存（密码只显示一次）。</pre><div id="gmsg" class="msg"></div>
<h2 style="margin-top:22px">账号列表</h2><table><thead><tr><th>账号</th><th>时长/天</th><th>到期</th><th>状态</th><th>操作</th></tr></thead><tbody id="acctBody"></tbody></table>
<h2 style="margin-top:22px">API 配置</h2><div class="grid"><div><label>上游 API 地址</label><input id="upstream_base"></div><div><label>模型</label><input id="model"></div></div>
<label>API Key（留空保持原值）</label><input id="upstream_key" type="password">
<div class="grid"><div><label>站点名称</label><input id="site_name"></div><div><label>默认时长/分</label><input id="default_quota_minutes" type="number"></div></div>
<div class="row"><button onclick="saveCfg()">保存配置</button></div><div id="cmsg" class="msg"></div>
<pre id="status">状态：未加载</pre></div></div>
<script>
let T='';
function show(id,t,ok){const e=document.getElementById(id);e.textContent=t;e.className='msg '+(ok?'ok':'err')}
async function api(p,m,b){const r=await fetch(p,{method:m||'GET',headers:{'Content-Type':'application/json','X-Admin-Token':T},body:b?JSON.stringify(b):undefined});return await r.json()}
async function login(){const r=await api('/_admin/login','POST',{username:document.getElementById('user').value,password:document.getElementById('pass').value});
 if(r.success){T=r.token;document.getElementById('panel').style.display='block';show('lmsg','登录成功',true);loadAll()}else show('lmsg',r.message||'登录失败',false)}
async function loadAll(){const c=await api('/_admin/config');if(!c.success)return;const d=c.data||{};
 for(const k of ['upstream_base','model','site_name','default_quota_minutes'])document.getElementById(k).value=d[k]||'';
 document.getElementById('domain').value=d.account_domain||'';
 document.getElementById('upstream_key').placeholder=d.upstream_key_masked?'当前: '+d.upstream_key_masked:'sk-...';
 const a=await api('/_admin/accounts');const rows=(a.data||[]).map(x=>`<tr><td>${x.account}</td><td>${x.quota_minutes}</td><td>${x.expire_at?new Date(x.expire_at*1000).toLocaleString():'-'}</td><td>${x.enabled?'启用':'停用'}</td><td><button class="danger" onclick="delAcct('${x.account}')">删除</button></td></tr>`).join('');
 document.getElementById('acctBody').innerHTML=rows||'<tr><td colspan="5">暂无账号</td></tr>';
 const s=await api('/_admin/status');document.getElementById('status').textContent=JSON.stringify(s.data||s,null,2)}
async function generate(){const b={prefix:document.getElementById('prefix').value,domain:document.getElementById('domain').value,count:+document.getElementById('count').value,password_length:+document.getElementById('plen').value,quota_minutes:+document.getElementById('quota').value,valid_days:+document.getElementById('days').value};
 const r=await api('/_admin/accounts/generate','POST',b);show('gmsg',r.message||'',!!r.success);if(r.success){document.getElementById('genOut').textContent=(r.data||[]).map(x=>`${x.account}\t${x.password}\t${x.quota_minutes}分钟\t${new Date(x.expire_at*1000).toLocaleDateString()}`).join('\n');loadAll()}}
async function delAcct(a){if(!confirm('删除账号 '+a+'?'))return;const r=await api('/_admin/accounts/delete','POST',{account:a});show('gmsg',r.message||'',!!r.success);loadAll()}
async function saveCfg(){const b={upstream_base:document.getElementById('upstream_base').value,model:document.getElementById('model').value,site_name:document.getElementById('site_name').value,account_domain:document.getElementById('domain').value,default_quota_minutes:+document.getElementById('default_quota_minutes').value};
 const k=document.getElementById('upstream_key').value;if(k)b.upstream_key=k;
 const r=await api('/_admin/config','POST',b);show('cmsg',r.message||'',!!r.success);loadAll()}
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StandaloneSite/" + VERSION

    def log_message(self, fmt: str, *args: Any) -> None:
        print("[%s] %s" % (self.address_string(), fmt % args), flush=True)

    def cors_headers(self) -> None:
        """跨域支持：前端部署在 GitHub Pages、后端独立部署时必需。
        前端 axios 带 withCredentials，CORS 不能用 '*'，必须回显 Origin
        并附带 Allow-Credentials，否则浏览器直接拒绝响应。"""
        origin = self.headers.get("Origin", "")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, X-Admin-Token, X-Requested-With, Accept")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        self.send_header("Access-Control-Max-Age", "86400")

    def send_json(self, code: int, obj: Any, extra: dict[str, str] | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.cors_headers()
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        raw = getattr(self, "_body_cache", None)
        if raw is None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b""
            self._body_cache = raw
        if not raw:
            return {}
        try:
            d = json.loads(raw.decode("utf-8"))
            return d if isinstance(d, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- 管理接口 ----------
    def handle_admin(self, path: str) -> None:
        cfg = load_config()
        if path == "/_admin/login" and self.command == "POST":
            p = self.read_json()
            ok = (str(p.get("username", "")) == cfg.get("admin_user") and
                  verify_password(str(p.get("password", "")), cfg.get("admin_salt", ""), cfg.get("admin_hash", "")))
            if not ok:
                self.send_json(401, {"success": False, "message": "管理员账号或密码错误"})
            else:
                self.send_json(200, {"success": True, "token": new_session(), "expires_in": 3600})
            return
        token = self.headers.get("X-Admin-Token", "")
        if not valid_session(token):
            self.send_json(401, {"success": False, "message": "管理会话无效或已过期"})
            return

        if path == "/_admin/status" and self.command == "GET":
            with db() as conn:
                total = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
                active = conn.execute("SELECT COUNT(*) FROM accounts WHERE enabled=1 AND expire_at>?", (now(),)).fetchone()[0]
            self.send_json(200, {"success": True, "data": {
                "version": VERSION, "uptime_seconds": int(now() - START_TIME),
                "accounts_total": total, "accounts_active": active,
                "upstream_ready": bool(cfg.get("upstream_key")),
                "mode": "independent",
            }})
            return

        if path == "/_admin/config" and self.command == "GET":
            self.send_json(200, {"success": True, "data": public_config(cfg)})
            return

        if path == "/_admin/config" and self.command == "POST":
            p = self.read_json()
            updated = dict(cfg)
            for key in ("upstream_base", "upstream_key", "model", "site_name", "account_domain"):
                if key in p and isinstance(p[key], str):
                    updated[key] = p[key].strip()
            if str(p.get("upstream_key", "")).startswith("*") and "****" in str(p.get("upstream_key", "")):
                updated["upstream_key"] = cfg.get("upstream_key", "")
            for key in ("default_quota_minutes", "default_valid_days"):
                if key in p:
                    try:
                        updated[key] = int(p[key])
                    except (TypeError, ValueError):
                        pass
            save_config(updated)
            self.send_json(200, {"success": True, "data": public_config(updated), "message": "配置已保存并生效"})
            return

        if path == "/_admin/accounts" and self.command == "GET":
            with db() as conn:
                rows = conn.execute("SELECT account,quota_minutes,expire_at,enabled,created_at FROM accounts ORDER BY created_at DESC").fetchall()
            data = [{"account": r[0], "quota_minutes": r[1], "expire_at": r[2],
                     "enabled": bool(r[3]), "created_at": r[4]} for r in rows]
            self.send_json(200, {"success": True, "data": data})
            return

        if path == "/_admin/accounts/generate" and self.command == "POST":
            p = self.read_json()
            try:
                count = max(1, min(int(p.get("count", 1)), 500))
                plen = max(6, min(int(p.get("password_length", 12)), 32))
                quota = max(1, int(p.get("quota_minutes", cfg.get("default_quota_minutes", 1440))))
                days = max(1, int(p.get("valid_days", cfg.get("default_valid_days", 30))))
            except (TypeError, ValueError):
                self.send_json(400, {"success": False, "message": "参数格式错误"})
                return
            prefix = str(p.get("prefix", "user")).strip() or "user"
            # domain 显式传空字符串 = 生成纯账号（如 user123456）；未传才用全局默认
            if "domain" in p:
                domain = str(p.get("domain") or "").strip().lstrip("@")
            else:
                domain = str(cfg.get("account_domain", "")).strip().lstrip("@")
            expire = now() + days * 86400
            created: list[dict[str, Any]] = []
            with db() as conn:
                for i in range(count):
                    while True:
                        local = "%s%06d" % (prefix, int(now()) % 100000 + i + secrets.randbelow(900000))
                        account = local + ("@" + domain if domain else "")
                        if not conn.execute("SELECT 1 FROM accounts WHERE account=?", (account,)).fetchone():
                            break
                    pwd = gen_password(plen)
                    salt = secrets.token_hex(16)
                    conn.execute(
                        "INSERT INTO accounts(account,salt,pwd_hash,quota_minutes,expire_at,enabled,created_at) "
                        "VALUES(?,?,?,?,?,1,?)",
                        (account, salt, hash_password(pwd, salt), quota, expire, now()))
                    created.append({"account": account, "password": pwd, "quota_minutes": quota, "expire_at": expire})
                conn.commit()
            self.send_json(200, {"success": True, "data": created, "message": "已生成 %d 个账号" % len(created)})
            return

        if path == "/_admin/accounts/delete" and self.command == "POST":
            p = self.read_json()
            account = str(p.get("account", ""))
            with db() as conn:
                conn.execute("DELETE FROM accounts WHERE account=?", (account,))
                conn.commit()
            self.send_json(200, {"success": True, "message": "账号已删除"})
            return

        if path == "/_admin/accounts/update" and self.command == "POST":
            p = self.read_json()
            account = str(p.get("account", ""))
            sets, vals = [], []
            for key, col in (("quota_minutes", "quota_minutes"), ("expire_at", "expire_at"), ("enabled", "enabled")):
                if key in p:
                    sets.append(col + "=?")
                    vals.append(int(p[key]))
            if sets:
                vals.append(account)
                with db() as conn:
                    conn.execute("UPDATE accounts SET " + ",".join(sets) + " WHERE account=?", vals)
                    conn.commit()
            self.send_json(200, {"success": True, "message": "账号已更新"})
            return

        self.send_json(404, {"success": False, "message": "未知管理接口"})

    # ---------- 站点业务接口 ----------
    def token_or_401(self) -> str | None:
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else auth
        account = token_account(token)
        if not account:
            self.send_json(401, {"code": 401, "type": "error", "message": "登录已过期，请重新登录"})
            return None
        return account

    # 除「账号 + 密码」外，原站所有登录/注册/找回/验证码/第三方入口一律关闭
    DENIED_AUTH_KEYWORDS = (
        "userregistration", "registration", "loginphone", "captcha",
        "gettokenbyemail", "gettokenbyloginid", "sendemailcode", "sendsmscode",
        "sendcode", "wechat", "weixin", "oauth", "thirdparty",
        "forgetpass", "resetpass", "findpass", "bindemail", "bindphone",
    )

    def handle_site_api(self, path: str) -> None:
        cfg = load_config()
        low = path.lower()
        if any(k in low for k in self.DENIED_AUTH_KEYWORDS):
            self.send_json(403, {"code": 403, "type": "error",
                                 "message": "本站仅支持管理软件生成的账号密码登录，该登录/注册方式已关闭"})
            return

        if path in ("/GptService/api/SysAuth/Login", "/GptService/api/sysAuth/login"):
            p = self.read_json()
            account = str(p.get("account") or p.get("username") or p.get("email") or "")
            pwd = str(p.get("password") or "")
            token = login_account(account, pwd)
            if not token:
                self.send_json(200, {"code": 500, "type": "error", "message": "账号或密码错误，或账号已过期/停用"})
                return
            result = {"accessToken": token, "token": token, "userId": int(now()), "account": account}
            self.send_json(200, {"code": 200, "type": "success", "result": result,
                                 "data": result, "accessToken": token})
            return

        if path == "/GptService/api/SysAuth/LoginByToken" or path == "/GptService/api/sysAuth/userInfo":
            account = self.token_or_401()
            if not account:
                return
            self.send_json(200, {"code": 200, "type": "success",
                                 "result": {"account": account, "userId": int(now())}, "data": {"account": account}})
            return

        if path == "/GptService/api/sysAuth/logout":
            self.send_json(200, {"code": 200, "type": "success"})
            return

        if path == "/GptService/api/GptOrderInfo/Session":
            self.send_json(200, {"code": 200, "type": "success", "result": {
                "newUserFreeMinutes": 0,
                "checkInFreeMinutes": 0,
                "checkInFreeMinutes3_5": 0,
                "siteName": cfg.get("site_name", "ChatGPT Web"),
                "emailWhiteList": [],
                "registrationEnabled": False,
                "notice": "账号由管理员统一生成，站外注册已关闭",
            }, "data": {"siteName": cfg.get("site_name", "ChatGPT Web")}})
            return

        if path == "/GptService/api/GptOrderInfo/GetGptOrderInfoByUser":
            account = self.token_or_401()
            if not account:
                return
            user = get_user(account)
            if not user:
                self.send_json(200, {"code": 500, "type": "error", "message": "账号不存在"})
                return
            remain = max(0, min(int(user["quota_minutes"]), int((user["expire_at"] - now()) / 60)))
            order = {
                "itemId": "AccountPrivate4.0",
                "orderQty": remain,
                "uom": "分钟",
                "createdChannel": "AdminGenerated",
                "endDate": user["expire_at"],
                "carList": [],
                "accountList": None,
            }
            self.send_json(200, {"code": 200, "type": "success",
                                 "result": {"userId": int(user["created_at"]), "account": account, "orderInfos": [order]},
                                 "data": {"orderInfos": [order]}})
            return

        if path == "/GptService/api/GptOrderInfo/NewUserFreeMinutesCheckIn" or path == "/GptService/api/GptOrderInfo/CheckIn":
            self.send_json(200, {"code": 500, "type": "error", "message": "本站点账号由管理员生成，不支持自助领取"})
            return

        if path == "/GptService/api/GptOrderInfo/GetGoods":
            self.send_json(200, {"code": 200, "type": "success", "result": [], "data": []})
            return

        if path == "/GptService/api/GptOrderInfo/GetNoticeList":
            self.send_json(200, {"code": 200, "type": "success", "result": [
                {"title": "账号说明", "content": "本站账号密码由管理员生成发放，不支持自助注册。", "createTime": now()}
            ], "data": []})
            return

        if path == "/GptService/api/sysConfig/sysInfo":
            self.send_json(200, {"code": 200, "type": "success", "result": {
                "title": cfg.get("site_name", "ChatGPT Web"), "version": VERSION, "registrationEnabled": False,
            }, "data": {}})
            return

        if path == "/GptService/api/Gpt/GetChatGptConfig":
            self.send_json(200, {"code": 200, "type": "success", "result": {
                "apiBase": "/v1", "model": cfg.get("model", ""), "stream": True,
            }, "data": {}})
            return

        if path == "/GptService/api/Gpt/QueryConversations":
            self.send_json(200, {"code": 200, "type": "success", "result": [], "data": []})
            return

        # 未知业务接口返回空成功，避免原站前端因缺失接口报错
        self.send_json(200, {"code": 200, "type": "success", "result": {}, "data": {}})

    # ---------- 第三方 API 代理 ----------
    def proxy_upstream(self) -> None:
        cfg = load_config()
        target = cfg.get("upstream_base", DEFAULTS["upstream_base"]).rstrip("/") + self.path
        body = getattr(self, "_body_cache", None) or None
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP_HEADERS and k.lower() not in ("authorization", "host")}
        key = cfg.get("upstream_key", "")
        if key:
            headers["Authorization"] = "Bearer " + key
        headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(target, data=body, headers=headers, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=120, context=CTX) as resp:
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                stream = "text/event-stream" in ctype
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.cors_headers()
                if stream:
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    while True:
                        chunk = resp.read(4096)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                else:
                    data = resp.read()
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_json(e.code, {"error": {"message": "上游返回 %d" % e.code, "detail": data.decode("utf-8", "replace")[:600]}})
        except Exception as e:
            self.send_json(502, {"error": {"message": "API 代理失败: %s" % e}})

    # ---------- 静态站点 ----------
    def serve_static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/list/")
            self.end_headers()
            return
        rel = path.lstrip("/")
        full = (SITE_DIR / rel).resolve()
        try:
            full.relative_to(SITE_DIR.resolve())
        except ValueError:
            self.send_json(403, {"message": "Forbidden"})
            return
        if full.is_dir():
            full = full / "index.html"
        if not full.exists():
            self.send_json(404, {"message": "Not Found"})
            return
        ctype = mimetypes.guess_type(str(full))[0] or "application/octet-stream"
        data = full.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.cors_headers()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.dispatch()

    def do_POST(self) -> None:
        self.dispatch()

    def do_PUT(self) -> None:
        self.dispatch()

    def dispatch(self) -> None:
        # 先消费请求体，避免 keep-alive 下残留字节污染下一个请求行
        self._body_cache = None
        if self.command in ("POST", "PUT", "PATCH"):
            length = int(self.headers.get("Content-Length", "0") or 0)
            self._body_cache = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        if path.startswith("/_admin/login"):
            self.handle_admin(path)
            return
        if path.startswith("/_admin/"):
            self.handle_admin(path)
            return
        if path == "/health":
            self.send_json(200, {"ok": True, "version": VERSION})
            return
        if path == "/_site/info":
            cfg = load_config()
            self.send_json(200, {"code": 200, "success": True, "data": {
                "site_name": cfg.get("site_name", "ChatGPT Web"),
                "account_domain": cfg.get("account_domain", ""),
                "login_mode": "account_password_only",
                "registration_enabled": False,
                "notice": "账号与密码由管理软件生成发放，本站不开放注册、验证码或第三方登录",
            }})
            return
        if path.startswith("/v1/"):
            self.proxy_upstream()
            return
        if path.startswith("/GptService/api/"):
            self.handle_site_api(path)
            return
        self.serve_static(path)


def main() -> None:
    ap = argparse.ArgumentParser(description="独立克隆站点服务器")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--init-admin", nargs=2, metavar=("USER", "PASSWORD"))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.init_admin:
        init_admin(args.init_admin[0], args.init_admin[1])
        return

    cfg = load_config()
    if not cfg.get("admin_hash") or not cfg.get("jwt_secret"):
        print("尚未初始化管理员，请先运行: python standalone_server.py --init-admin admin '你的密码'", file=sys.stderr)
        sys.exit(2)
    init_db()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("=" * 62)
    print("独立站点服务器 %s 已启动" % VERSION)
    print("站点:     http://127.0.0.1:%d/list/" % args.port)
    print("登录方式: 仅账号 + 密码（由 SiteAdmin.exe 生成），注册/验证码/第三方已关闭")
    print("管理页:   http://127.0.0.1:%d/_admin/login" % args.port)
    print("API 代理: /v1/chat/completions -> %s" % cfg.get("upstream_base"))
    print("账号库:   %s" % DB_PATH)
    print("=" * 62)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open("http://127.0.0.1:%d/_admin/login" % args.port)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
