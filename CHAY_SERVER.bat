@echo off
title Smart Parking Server - QLDA CNTT
chcp 65001 > nul
cls
echo ======================================================================
echo       HỆ THỐNG SMART PARKING WEB APP - IS60A QLDA CNTT
echo ======================================================================
echo.
echo [*] Dang khoi dong Web Server tai cong 8000...
echo [*] Tu dong mo trinh duyet tai: http://localhost:8000
echo [*] De dong may chu, hay dong cua so nay hoac an to hop phim Ctrl + C.
echo.
cd /d "%~dp0"
timeout /t 1 > nul
start http://localhost:8000
python -u app.py
pause
