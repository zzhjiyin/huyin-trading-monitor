@echo off
REM ==== 切换到 UTF-8，防止中文乱码 ====
chcp 65001 >nul
REM ==== 关键：强制 Python 标准输出用 UTF-8 编码 ====
set PYTHONIOENCODING=utf-8
REM 激活 conda 环境
call "C:\ProgramData\anaconda3\Scripts\activate.bat" quant_env

REM 运行实时信号脚本（无 GUI）
python E:\沪银\ag_realtime_signaler.py>> "E:\沪银\ag_realtime_signaler.log" 2>&1

REM 退出
exit
