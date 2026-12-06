@echo off
REM Jalankan BTC Whale Alert (Windows)
cd /d %~dp0
python whale_alert.py %*
pause
