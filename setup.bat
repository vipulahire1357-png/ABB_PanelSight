@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ==============================================================
echo  ABB PanelSight 1.0.0 - setup
echo ==============================================================

set "PY="
where py >nul 2>&1
if errorlevel 1 goto try_python
py -3.11 -c "import sys" >nul 2>&1
if errorlevel 1 goto try_python
set "PY=py -3.11"
goto have_python

:try_python
where python >nul 2>&1
if errorlevel 1 goto no_python
python -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) else 1)" >nul 2>&1
if errorlevel 1 goto no_python
set "PY=python"
goto have_python

:no_python
echo [ERROR] Python 3.11 was not found.
echo         Install Python 3.11 64-bit from https://www.python.org/downloads/windows/
echo         and enable the "py launcher" option, then run setup.bat again.
goto fail

:have_python
echo [1/6] Using Python: %PY%
%PY% --version

if exist ".venv\Scripts\python.exe" goto venv_ok
echo [2/6] Creating virtual environment .venv
%PY% -m venv .venv
if errorlevel 1 goto fail
goto venv_done
:venv_ok
echo [2/6] Existing virtual environment found: .venv
:venv_done

echo [3/6] Installing dependencies - this needs internet or an internal package mirror
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo [4/6] Creating application folders
if not exist "data" mkdir "data"
if not exist "data\logs" mkdir "data\logs"
if not exist "output" mkdir "output"

if exist ".env" goto env_kept
copy ".env.example" ".env" >nul
if errorlevel 1 goto fail
echo [5/6] Created .env from .env.example - demo mode, mock provider
goto env_done
:env_kept
echo [5/6] Existing .env kept unchanged
:env_done

echo [6/6] Initialising database and running health check
".venv\Scripts\python.exe" main.py --init-db
if errorlevel 1 goto fail
".venv\Scripts\python.exe" main.py --health
if errorlevel 1 goto health_warn

echo.
echo [SUCCESS] Setup complete.
echo           demo.bat  - offline demonstration with simulated provider
echo           run.bat   - start PanelSight with the settings in .env
echo           test.bat  - run automated tests
pause
exit /b 0

:health_warn
echo.
echo [WARNING] Setup finished but the health check reported problems - see messages above.
echo           Check provider settings in .env. Demo mode works without an API key.
pause
exit /b 1

:fail
echo.
echo [FAILED] Setup did not complete. Read the error above, fix it and run setup.bat again.
pause
exit /b 1
