@echo off
rem ============================================
rem  Arcaea score site launcher
rem  Double-click this file to start.
rem  NOTE: keep this file ASCII-only + CRLF.
rem ============================================
setlocal
cd /d "%~dp0"

set "PY=D:\anaconda\python.exe"
if not exist "%PY%" set "PY=python"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

"%PY%" start.py %*
if errorlevel 1 (
  echo.
  echo [launcher failed] see the message above
  pause
)
endlocal