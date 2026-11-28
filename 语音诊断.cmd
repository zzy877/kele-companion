@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage, so non-ASCII
rem text here would be treated as bogus commands. Python prints all Chinese.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Voice Diagnostics

echo ============================================================
echo   Voice capability check
echo ============================================================
echo.
echo   This checks: text-to-speech, speech recognition, microphone.
echo   No sound will be played. Send the output to me afterwards.
echo.
echo   Press any key to start...
pause >nul

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo [ERROR] python not found. Reinstall Python and enable "Add Python to PATH".
  echo.
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0test_voice.py"
set EXITCODE=%errorlevel%

echo.
echo ============================================================
echo   Done. Exit code: %EXITCODE%
echo ============================================================
echo.
echo   To hear her voice:      python test_voice.py --play
echo   To test the microphone: python test_voice.py --listen
echo.
pause
