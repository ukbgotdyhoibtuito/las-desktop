@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or later is required for source-run setup.
  pause
  exit /b 1
)
py -3 -m venv .venv-web
if errorlevel 1 goto failed
.venv-web\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto failed
.venv-web\Scripts\python.exe -m pip install -r requirements-web.txt
if errorlevel 1 goto failed
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\prepare-engine.ps1" -DestinationRoot "runtime\llama"
if errorlevel 1 goto failed
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\prepare-sd.ps1" -DestinationRoot "runtime\sd"
if errorlevel 1 goto failed
echo Web UI setup complete. Run run-web.bat.
pause
exit /b 0
:failed
echo Setup failed. See the error above.
pause
exit /b 1
