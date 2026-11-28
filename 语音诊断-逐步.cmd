@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Voice Diagnosis

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found. Reinstall Python and enable "Add Python to PATH".
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0diagnose_voice.py"
echo.
echo ============================================================
echo   Send the output above to me.
echo ============================================================
pause
