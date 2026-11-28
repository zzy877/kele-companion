@echo off
rem ASCII only: cmd.exe parses batch files with the ANSI codepage.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Speech Model Comparison

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found.
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0test_stt_models.py" --seconds 8 --save "%~dp0data\my-voice.wav"
set EXITCODE=%errorlevel%

echo.
echo ============================================================
echo   Done. Exit code: %EXITCODE%
echo ============================================================
echo.
echo   Your recording was saved to data\my-voice.wav
echo   Send me the output above and I will pick the best model.
echo.
pause
