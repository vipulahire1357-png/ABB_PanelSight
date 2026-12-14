@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto no_venv
echo ==============================================================
echo  ABB PanelSight - DEMO MODE
echo  Simulated mock provider, synthetic images, demonstration
echo  reference. No API key, no network, no image upload.
echo  Results are SIMULATED and never authorize a release.
echo ==============================================================
".venv\Scripts\python.exe" main.py --demo --test-images
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%

:no_venv
echo [ERROR] Virtual environment not found. Run setup.bat first.
pause
exit /b 1
