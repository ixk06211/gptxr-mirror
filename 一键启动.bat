@echo off
chcp 65001 >nul
setlocal
title 独立站点 - 一键启动
cd /d "%~dp0"

echo ==========================================================
echo    独立站点一键启动：后端 + 公网通道 + 打开网页
echo ==========================================================
echo.

REM ---- 1. 后端服务器（账号库 / 登录 / API 代理） ----
netstat -ano | findstr /C:":9000 " | findstr /C:"LISTENING" >nul 2>&1
if errorlevel 1 (
  echo [1/3] 正在启动站点服务器...
  start "" /MIN "%~dp0dist\StandaloneServer.exe" --no-browser --port 9000
) else (
  echo [1/3] 站点服务器已在运行
)

REM ---- 2. 公网 HTTPS 通道 ----
tasklist /FI "IMAGENAME eq cloudflared.exe" 2>nul | find /I "cloudflared.exe" >nul
if errorlevel 1 (
  echo [2/3] 正在建立公网通道（约 10 秒）...
  if exist "%~dp0tools\tunnel.log" del /q "%~dp0tools\tunnel.log"
  start "" /MIN "%~dp0tools\start_tunnel.bat"
) else (
  echo [2/3] 公网通道已在运行
)

REM ---- 3. 打开线上网页（自动带上当前后端地址） ----
echo [3/3] 正在打开网页...
where node >nul 2>&1
if errorlevel 1 (
  start "" "https://ixk06211.github.io/gptxr-mirror/list/"
) else (
  node "%~dp0tools\open_site.js"
)

echo.
echo 完成。浏览器里输入管理软件生成的账号密码即可登录。
echo 生成账号 / 更换 API：双击 dist\SiteAdmin.exe（管理员 admin）
echo 这个窗口可以关掉，服务会在后台继续运行；重开电脑后再双击本文件即可。
echo ==========================================================
timeout /t 10 >nul
