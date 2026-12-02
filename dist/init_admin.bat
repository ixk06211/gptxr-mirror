@echo off
chcp 65001 >nul
cd /d "%~dp0"
set /p ADMUSER=管理员账号（默认 admin）:
if "%ADMUSER%"=="" set ADMUSER=admin
set /p ADMPASS=管理员密码:
StandaloneServer.exe --init-admin %ADMUSER% %ADMPASS%
echo.
echo 初始化完成。现在双击 StandaloneServer.exe 启动站点。
pause
