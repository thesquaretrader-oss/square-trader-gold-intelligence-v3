@echo off
title Square Trader Gold Intelligence - fast mode
cd /d "%~dp0"
set SYNC_WITH_GITHUB=1
:start
python app.py --mode loop
echo Fast mode stopped. Restarting in 15 seconds... (close this window to stop)
timeout /t 15 /nobreak >nul
goto start
