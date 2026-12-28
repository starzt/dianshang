@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [start] Using Anaconda env ai0923: D:/anaconda3/envs/ai0923/python.exe
"D:/anaconda3/envs/ai0923/python.exe" run.py %*
