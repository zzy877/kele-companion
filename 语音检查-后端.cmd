@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Voice Check

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found.
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0check_voice_backends.py"
echo.
pause
