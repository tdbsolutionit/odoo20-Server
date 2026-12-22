@echo off
setlocal
cd /d "%~dp0..\..\.."
if "%~1"=="" (
  echo Usage: listen.cmd DATABASE
  exit /b 2
)
".venv\Scripts\python.exe" odoo-bin shell -c odoo.conf -d "%~1" --no-http --max-cron-threads=0 < "%~dp0listen.py"
