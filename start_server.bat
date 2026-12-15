@echo off
chcp 65001 >nul
title TikSave HD - Tai Video TikTok HD va Nhan Dien Gio Hang
cd /d "%~dp0"
echo ==============================================================
echo   Dang khoi dong TikSave HD Web App...
echo   Trinh duyet se tu dong mo de ban quet ma QR tren dien thoai
echo ==============================================================
start "" "http://localhost:8686"
python server.py
pause
