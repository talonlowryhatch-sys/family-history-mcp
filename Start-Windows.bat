@echo off
rem Double-click to start the app. It opens in your browser; close this window to stop it.
cd /d "%~dp0"
if not exist .venv\Scripts\family-history-app.exe (
  echo Not installed yet. Double-click Install-Windows.bat first.
  pause
  exit /b 1
)
.venv\Scripts\family-history-app.exe %*
if errorlevel 1 pause
