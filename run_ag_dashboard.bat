@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set "BASE_DIR=%~dp0"

start "AG Price Loop" cmd /k "call C:\ProgramData\anaconda3\Scripts\activate.bat quant_env && cd /d \"%BASE_DIR%\" && call run_realtime_price_loop.bat"
start "AG Macro Loop" cmd /k "call C:\ProgramData\anaconda3\Scripts\activate.bat quant_env && cd /d \"%BASE_DIR%\" && call run_macro_news_loop.bat"

call C:\ProgramData\anaconda3\Scripts\activate.bat quant_env
cd /d "%BASE_DIR%"
python ag_monitor_gui.py
