@echo off
cd /d "%~dp0"
cloudflared.exe tunnel --url http://127.0.0.1:9000 --no-autoupdate > tunnel.log 2>&1
