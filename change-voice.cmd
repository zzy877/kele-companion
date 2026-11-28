@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Change Voice

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found.
  echo Install Python 3 and enable "Add Python to PATH".
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0change_voice.py"
if errorlevel 1 (
  echo.
  echo Something went wrong. Send me the text above.
  pause
)
