@echo off
REM ==== 切换到 UTF-8，防止中文乱码 ====
chcp 65001 >nul
REM ==== 关键：强制 Python 标准输出用 UTF-8 编码 ====
set PYTHONIOENCODING=utf-8
REM ==== 激活你的 conda 环境（把路径改成你自己的）====
REM 例：C:\Users\12370\anaconda3 或 miniconda3
call "C:\ProgramData\anaconda3\Scripts\activate.bat" quant_env

REM ==== 切到脚本所在目录 ====
cd /d "E:\沪银"

REM ==== 运行实时信号脚本，日志追加到 log 文件 ====
python ag_realtime_signaler.py >> "E:\沪银\ag_realtime_signaler.log" 2>&1
