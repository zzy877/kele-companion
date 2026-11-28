@echo off
rem ASCII only
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Keyoke - Camera Check

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found.
  pause
  exit /b 1
)

set PYTHONIOENCODING=utf-8
python "%~dp0admin\camera_check.py"
echo.
pause
