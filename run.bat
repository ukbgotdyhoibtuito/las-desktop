@echo off
setlocal
cd /d "%~dp0"
if exist "Local AI Studio.exe" (
  start "" "Local AI Studio.exe"
  exit /b 0
)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" las_desktop.py
) else (
  py -3 las_desktop.py
)
if errorlevel 1 pause
