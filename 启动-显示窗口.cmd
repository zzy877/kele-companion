@echo off
rem ASCII only: cmd.exe parses this file with the ANSI codepage, so non-ASCII
rem text here would be parsed as bogus commands. Python prints all Chinese.
rem Use this entry when you want to READ THE LOG in a window.
rem Closing this window stops the service.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Server Log Window

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found. Reinstall Python and enable "Add Python to PATH".
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
echo Starting... the browser will open http://127.0.0.1:8721/
echo Keep this window open; closing it stops the service.
echo.
start "" http://127.0.0.1:8721/
python run.py --port 8721

echo.
echo Service stopped.
pause
