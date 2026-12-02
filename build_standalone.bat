@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  构建独立站点 EXE
echo ============================================

python -m PyInstaller --onefile --noconsole --clean ^
  --name StandaloneServer standalone_server.py ^
  --add-data "site;site" ^
  --distpath dist --workpath build --specpath .

python -m PyInstaller --onefile --noconsole --clean ^
  --name SiteAdmin standalone_admin.py ^
  --distpath dist --workpath build --specpath .

echo.
echo 完成：dist\StandaloneServer.exe  和  dist\SiteAdmin.exe
pause
