@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage and decodes
rem command-line arguments with the console codepage, so any non-ASCII text here
rem would break. All Chinese text lives in voice.py (UTF-8 is reliable there).
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Voice Test

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found. Reinstall Python and enable "Add Python to PATH".
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0voice.py" --demo

if errorlevel 1 (
  echo.
  echo Tip: for a more natural voice run:  python -m pip install edge-tts
  echo.
  pause
)
