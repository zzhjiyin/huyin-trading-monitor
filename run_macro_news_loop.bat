@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set "BASE_DIR=%~dp0"
call C:\ProgramData\anaconda3\Scripts\activate.bat quant_env
cd /d "%BASE_DIR%"

python macro_news_refresh.py --daemon
