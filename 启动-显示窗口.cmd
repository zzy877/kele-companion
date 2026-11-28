@echo off
rem ASCII only. The profile-aware launcher checks service identity.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "KELE_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "KELE_PYTHON=%~dp0.venv\Scripts\python.exe"
"%KELE_PYTHON%" start.py %*
if errorlevel 1 pause
