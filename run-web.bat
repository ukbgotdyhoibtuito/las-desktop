@echo off
setlocal
cd /d "%~dp0"
if exist ".venv-web\Scripts\python.exe" (
  ".venv-web\Scripts\python.exe" web_desktop.py
) else (
  py -3 web_desktop.py
)
if errorlevel 1 (
  echo.
  echo Web UI start failed. Check WebView2 Runtime and run setup-web.bat.
  pause
)
