@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto no_venv
".venv\Scripts\python.exe" -m pytest --version >nul 2>&1
if errorlevel 1 (
  echo Installing test dependencies from requirements-dev.txt
  ".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
  if errorlevel 1 goto fail
)
echo ===== Automated test suite =====
".venv\Scripts\python.exe" -m pytest -v
set "RC=%ERRORLEVEL%"
echo ===== Offline end-to-end smoke test =====
".venv\Scripts\python.exe" scripts\smoke_test.py
if errorlevel 1 set "RC=1"
echo.
if "%RC%"=="0" (echo [PASSED] All tests passed.) else (echo [FAILED] Some tests failed - exit code %RC%.)
pause
exit /b %RC%

:no_venv
echo [ERROR] Virtual environment not found. Run setup.bat first.
pause
exit /b 1

:fail
echo [ERROR] Could not install test dependencies.
pause
exit /b 1
