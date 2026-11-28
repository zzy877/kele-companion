@echo off
rem ASCII only on purpose: cmd.exe parses this file using the ANSI codepage,
rem so any non-ASCII text here would be parsed/echoed as commands and error out.
rem All Chinese output is printed by Python instead (UTF-8 is reliable there).
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Voice Chat

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found. Reinstall Python and enable "Add Python to PATH".
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0voice.py" --loop
set EXITCODE=%errorlevel%

echo.
if not "%EXITCODE%"=="0" (
  echo [voice.py exited with code %EXITCODE%]
  echo.
  pause
)
