@echo off
chcp 65001 >nul
title KaloShopee - Phan Tich San Pham va KOL Shopee
cd /d "%~dp0"
echo Dang khoi dong KaloShopee Analytics tai http://127.0.0.1:8686 ...
python app.py
pause
