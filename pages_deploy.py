#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立版站点 -> GitHub Pages 部署工具

与 github_deploy/deploy.py 的区别：
  * 源目录是 standalone/site/list（含自研账号密码登录层）
  * 不把 API 基址写死成原站地址，而是统一改成运行时变量
    window.__STANDALONE_API_ORIGIN__，由 api-config.js 一行控制
  * 本地 EXE 版源码完全不动（同源 /GptService），只有构建产物被改写

用法：
  python pages_deploy.py --build-only
  python pages_deploy.py --token-file ../.deploy_token --repo gptxr-mirror --owner ixk06211
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "site" / "list"
BUILD_DIR = HERE / "_pages_build"
API_ROOT = "https://api.github.com"
REPO_DEFAULT = "gptxr-mirror"
BRANCH_DEFAULT = "main"

TEXT_EXT = {
    ".html", ".htm", ".js", ".mjs", ".cjs", ".css", ".json",
    ".svg", ".txt", ".map", ".yml", ".yaml", ".xml",
}
SKIP_NAMES = {".git", "node_modules", "__pycache__", ".DS_Store"}
MAX_TEXT_BYTES = 12 * 1024 * 1024

# 以 /GptService 开头的 JS 字符串字面量，以及 /_site/info
API_LITERAL_RE = re.compile(r'(["\'])(/GptService[^"\']*|/_site/info)\1')


def log(msg: str) -> None:
    print("[pages] " + msg, flush=True)


def die(msg: str) -> None:
    print("[ERROR] " + msg, file=sys.stderr, flush=True)
    sys.exit(1)


def run(cmd: list[str], cwd: Path | None = None, check: bool = True,
        secret: str | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        out = (proc.stdout + "\n" + proc.stderr).strip()
        if secret:
            out = out.replace(secret, "***TOKEN***")
        die("命令失败: %s\n%s" % (" ".join(cmd[:3]), out))
    return proc


def rewrite(text: str, prefix: str) -> str:
    """把 API 路径字面量改成运行时变量拼接；把根绝对路径改成 Pages 子路径。"""
    # 1) API 字面量：'/GptService/api/SysAuth/Login'
    #    -> window.__STANDALONE_API_ORIGIN__+'/GptService/api/SysAuth/Login'
    #    config.js 的 "VITE_API_URL": "/GptService" 同样被覆盖，
    #    bundle 里 baseURL:"/GptService" / replace("/GptService","") 亦覆盖。
    text = API_LITERAL_RE.sub(
        lambda m: "window.__STANDALONE_API_ORIGIN__+" + m.group(1) + m.group(2) + m.group(1),
        text)
    # 2) /list/、/upload/ 根绝对路径 -> /<repo>/list/...
    if prefix:
        for root_dir in ("list", "upload"):
            text = re.sub(r"(?<![\w@./-])/" + root_dir + r"/",
                          prefix + "/" + root_dir + "/", text)
    return text


def prepare_build(out: Path, repo: str) -> dict[str, Any]:
    if not SOURCE.is_dir():
        die("源目录不存在: %s" % SOURCE)

    out.mkdir(parents=True, exist_ok=True)
    for rel in ("index.html", "404.html", ".nojekyll", "CNAME",
                "list/api-config.js", "list/abs-shim.js"):
        p = out / rel
        if p.exists() and p.is_file():
            p.unlink()

    def ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in SKIP_NAMES}

    # SOURCE 本身就是 list/ 目录内容，需落到产物的 list/ 下，
    # 与 Pages 访问路径 /<repo>/list/ 对齐
    shutil.copytree(SOURCE, out / "list", ignore=ignore, dirs_exist_ok=True)
    prefix = "/" + repo.strip("/")

    scanned = 0
    changed: list[str] = []
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_EXT:
            continue
        if path.stat().st_size > MAX_TEXT_BYTES:
            continue
        try:
            old = path.read_text(encoding="utf-8", errors="strict")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        new = rewrite(old, prefix)
        if new != old:
            path.write_text(new, encoding="utf-8")
            changed.append(str(path.relative_to(out)))

    # 运行时后端地址：默认由环境变量 PAGES_API_ORIGIN 注入（留空 = 同源）
    # 网址支持 ?api=https://新域名 覆盖，隧道换域名时无需重新构建/推送
    default_origin = os.environ.get("PAGES_API_ORIGIN", "")
    head = (
        "/* 独立站点后端地址（StandaloneServer.exe 的公网地址）\n"
        " * 默认地址由 pages_deploy.py 的 PAGES_API_ORIGIN 环境变量生成。\n"
        " * 隧道换域名时无需重建，网址后加 ?api=https://新域名 即可覆盖。\n"
        " */\n"
        "window.__STANDALONE_API_ORIGIN__ = %r;\n" % default_origin
    )
    tail = (
        "(function () {\n"
        "  try {\n"
        "    var q = new URLSearchParams(window.location.search).get('api');\n"
        "    if (q && /^https?:\\/\\//.test(q)) {\n"
        "      window.__STANDALONE_API_ORIGIN__ = q.replace(/\\/+$/, '');\n"
        "    }\n"
        "  } catch (e) {}\n"
        "})();\n"
    )
    (out / "list" / "api-config.js").write_text(head + tail, encoding="utf-8")

    # 根跳转页（相对路径，自动适配 /<repo>/ 前缀）
    (out / "index.html").write_text(
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">\n"
        "<meta http-equiv=\"refresh\" content=\"0;url=./list/\">\n"
        "<script>location.replace('./list/')</script>\n"
        "<title>ChatGPT XR</title></head><body>Redirecting...</body></html>\n",
        encoding="utf-8")

    entry = out / "list" / "index.html"
    if not entry.exists():
        die("构建产物缺少 list/index.html")
    # 在所有其它脚本之前注入 api-config.js（相对路径，避免前缀耦合）
    html = entry.read_text(encoding="utf-8", errors="ignore")
    if "api-config.js" not in html:
        tag = '<script src="api-config.js?v=2"></script>\n'
        html = html.replace("<head>", "<head>\n" + tag, 1) if "<head>" in html else tag + html
        entry.write_text(html, encoding="utf-8")

    # SPA fallback
    shutil.copyfile(entry, out / "404.html")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    # 响应体里的 /upload/ 绝对路径修正（ORIGIN 运行时读取）
    shim = """(function () {
  var PREFIX = %s;
  function origin() { return window.__STANDALONE_API_ORIGIN__ || ''; }
  function fix(v) {
    if (typeof v !== 'string') return v;
    if (v.indexOf('/upload/') === 0) return origin() + v;
    if (PREFIX && v.indexOf('/list/') === 0) return PREFIX + v;
    return v;
  }
  var origSet = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (n, v) { return origSet.call(this, n, fix(v)); };
  try {
    var d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
    if (d && d.set) Object.defineProperty(HTMLImageElement.prototype, 'src', {
      get: function () { return d.get.call(this); },
      set: function (v) { d.set.call(this, fix(v)); },
      configurable: true
    });
  } catch (e) {}
  new MutationObserver(function (ms) {
    ms.forEach(function (m) {
      if (m.type !== 'attributes') return;
      var el = m.target, v = el.getAttribute(m.attributeName);
      if (v && (v.indexOf('/upload/') === 0 || (PREFIX && v.indexOf('/list/') === 0))) {
        origSet.call(el, m.attributeName, fix(v));
      }
    });
  }).observe(document, { subtree: true, attributes: true,
                         attributeFilter: ['src', 'href', 'data-src', 'poster'] });
})();
""" % json.dumps(prefix)
    (out / "list" / "abs-shim.js").write_text(shim, encoding="utf-8")
    for html_path in (entry, out / "404.html"):
        h = html_path.read_text(encoding="utf-8", errors="ignore")
        if "abs-shim.js" not in h:
            tag = '<script src="abs-shim.js"></script>\n'
            h = h.replace("<head>", "<head>\n" + tag, 1) if "<head>" in h else tag + h
            html_path.write_text(h, encoding="utf-8")

    return {
        "prefix": prefix,
        "files_total": sum(1 for p in out.rglob("*") if p.is_file()),
        "files_scanned": scanned,
        "files_rewritten": len(changed),
        "rewritten_sample": changed[:10],
        "build_dir": str(out),
    }


def github_api(method: str, path: str, token: str,
               payload: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "standalone-pages-deploy",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(API_ROOT + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            body = {"message": raw[:300]}
        return e.code, body
    except urllib.error.URLError as e:
        die("无法连接 GitHub API: %s" % e.reason)
    return 0, {}


def push(out: Path, owner: str, repo: str, branch: str, token: str, message: str) -> None:
    run(["git", "init", "-q"], cwd=out)
    run(["git", "checkout", "-q", "-B", branch], cwd=out)
    run(["git", "config", "user.email", "deploy@local"], cwd=out)
    run(["git", "config", "user.name", "WorkBuddy Deploy"], cwd=out)
    run(["git", "add", "-A"], cwd=out)
    if run(["git", "diff", "--cached", "--quiet"], cwd=out, check=False).returncode != 0:
        run(["git", "commit", "-q", "-m", message], cwd=out)
    clean_url = "https://github.com/%s/%s.git" % (owner, repo)
    # URL 内嵌凭证：本机 Git 的 http.extraheader 会被凭据链覆盖，实测无效
    auth_url = "https://%s@github.com/%s/%s.git" % (token, owner, repo)
    run(["git", "remote", "remove", "origin"], cwd=out, check=False)
    run(["git", "remote", "add", "origin", auth_url], cwd=out, secret=token)
    try:
        proc = run(["git", "push", "--force", "origin",
                    "HEAD:refs/heads/" + branch], cwd=out,
                   check=False, secret=token)
        if proc.returncode != 0:
            detail = (proc.stdout + "\n" + proc.stderr).replace(token, "***TOKEN***").strip()
            die("推送失败:\n%s" % detail)
    finally:
        # 无论成败都把凭证从 .git/config 里抹掉
        run(["git", "remote", "set-url", "origin", clean_url], cwd=out, check=False)
    log("已推送到 %s/%s@%s" % (owner, repo, branch))


def enable_pages(owner: str, repo: str, branch: str, token: str) -> dict[str, Any]:
    payload = {"source": {"branch": branch, "path": "/"}}
    code, data = github_api("POST", "/repos/%s/%s/pages" % (owner, repo), token, payload)
    if code in (201, 204):
        log("Pages 已启用")
    elif code in (409, 422):
        # Pages 通常已存在：先确认源分支一致，一致就无需 PATCH
        # （legacy build_type 的 PATCH 端点在部分账号下会返回 404）
        get_code, existing = github_api("GET", "/repos/%s/%s/pages" % (owner, repo), token)
        src = (existing.get("source") or {}) if isinstance(existing, dict) else {}
        if get_code == 200 and src.get("branch") == branch and src.get("path") == "/":
            log("Pages 已存在且源分支一致，无需重复配置")
        else:
            code, data = github_api("PATCH", "/repos/%s/%s/pages" % (owner, repo), token, payload)
            if code in (200, 204):
                log("Pages 配置已更新")
            elif code == 404:
                log("PATCH 端点不可用，按已存在处理，直接检查构建状态")
            else:
                die("更新 Pages 失败 (%s): %s" % (code, data.get("message", data)))
    elif code == 200:
        log("Pages 已存在")
    else:
        die("启用 Pages 失败 (%s): %s" % (code, data.get("message", data)))
    for _ in range(30):
        code, status = github_api("GET", "/repos/%s/%s/pages" % (owner, repo), token)
        if code == 200 and status.get("status") == "built":
            log("Pages 构建完成")
            return status
        time.sleep(2)
    log("Pages 仍在构建中，稍后刷新即可")
    return {}


def main() -> None:
    ap = argparse.ArgumentParser(description="独立版站点 GitHub Pages 部署")
    ap.add_argument("--repo", default=REPO_DEFAULT)
    ap.add_argument("--owner", default="")
    ap.add_argument("--branch", default=BRANCH_DEFAULT)
    ap.add_argument("--token", default="")
    ap.add_argument("--token-file", default="")
    ap.add_argument("--build-only", action="store_true")
    args = ap.parse_args()

    repo = args.repo.strip().strip("/")
    if not repo or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        die("--repo 非法")

    log("源目录: %s" % SOURCE)
    report = prepare_build(BUILD_DIR, repo)
    log("共 %d 个文件，扫描 %d 个文本，重写 %d 个" %
        (report["files_total"], report["files_scanned"], report["files_rewritten"]))
    log("路径前缀: %s" % report["prefix"])
    for f in report["rewritten_sample"]:
        log("  重写: " + f)
    if args.build_only:
        log("构建完成（未推送）: %s" % report["build_dir"])
        return

    token = args.token
    if not token and args.token_file:
        p = Path(args.token_file)
        if not p.exists():
            die("token 文件不存在: %s" % p)
        token = p.read_text(encoding="utf-8").strip()
    token = token or os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        die("缺少 token：用 --token-file 或环境变量 GITHUB_TOKEN 提供")

    owner = args.owner.strip()
    if not owner:
        code, me = github_api("GET", "/user", token)
        if code != 200:
            die("获取当前用户失败 (%s): %s" % (code, me.get("message", me)))
        owner = me["login"]
        log("仓库所有者: %s" % owner)

    push(BUILD_DIR, owner, repo, args.branch, token,
         "Deploy standalone account-password login site via WorkBuddy")
    status = enable_pages(owner, repo, args.branch, token)
    site = ((status.get("html_url") or
             "https://%s.github.io/%s/" % (owner, repo)).rstrip("/") + "/list/")
    print()
    print("=" * 64)
    print("部署完成")
    print("  仓库: https://github.com/%s/%s" % (owner, repo))
    print("  分支: %s" % args.branch)
    print("  站点: %s" % site)
    print("=" * 64)


if __name__ == "__main__":
    main()
