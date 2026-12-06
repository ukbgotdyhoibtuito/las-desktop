@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or later is required for the source-run setup.
  echo The ready-to-run Windows ZIP does not require Python to be installed.
  pause
  exit /b 1
)
py -3 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\prepare-engine.ps1" -DestinationRoot "runtime\llama"
if errorlevel 1 goto failed
echo Setup complete. The app, llama.cpp runtimes and future model data stay inside this folder.
echo Run run.bat to start the app.
pause
exit /b 0
:failed
echo Setup failed. See the error above.
pause
exit /b 1
