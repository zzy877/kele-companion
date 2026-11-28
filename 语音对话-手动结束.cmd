@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python "%~dp0voice.py" --loop --listen-mode manual
if errorlevel 1 pause
