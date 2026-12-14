@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto no_venv
if not exist ".env" goto no_env
".venv\Scripts\python.exe" main.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo PanelSight exited with code %RC%. Details: data\logs\panelsight.log
  pause
)
exit /b %RC%

:no_venv
echo [ERROR] Virtual environment not found. Run setup.bat first.
pause
exit /b 1

:no_env
echo [ERROR] .env not found. Run setup.bat, or copy .env.example to .env and edit it.
pause
exit /b 1
