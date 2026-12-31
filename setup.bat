@echo off
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0"
echo ==========================================
echo   GestureOS - Setup (Windows)
echo ==========================================
echo.

REM MediaPipe currently works best on Python 3.10 or 3.11 on Windows.
REM Prefer explicit versions so a newer default Python (e.g. 3.12/3.14) is not selected by mistake.
set "PY_CMD="

where py >nul 2>nul
if %errorlevel%==0 (
  py -3.11 -c "import sys" >nul 2>nul
  if !errorlevel! == 0 (
    set "PY_CMD=py -3.11"
  ) else (
    py -3.10 -c "import sys" >nul 2>nul
    if !errorlevel! == 0 (
      set "PY_CMD=py -3.10"
    )
  )
)

if "%PY_CMD%"=="" (
  where python >nul 2>nul
  if !errorlevel! == 0 (
    python -c "import sys; raise SystemExit(0 if sys.version_info[:2] in ((3,10),(3,11)) else 1)" >nul 2>nul
    if !errorlevel! == 0 (
      set "PY_CMD=python"
    )
  )
)

if "%PY_CMD%"=="" (
  echo [ERROR] Python 3.10 or 3.11 was not found.
  echo Detected other Python versions may be incompatible with MediaPipe.
  echo Please install Python 3.11 from https://www.python.org/downloads/release/python-3119/
  echo During install, check "Add python.exe to PATH".
  echo.
  pause
  exit /b 1
)

echo [INFO] Using Python command: %PY_CMD%
%PY_CMD% --version
if %errorlevel% neq 0 (
  echo [ERROR] Failed to run Python.
  pause
  exit /b 1
)

echo.
echo [INFO] Creating virtual environment in .venv ...
if exist ".venv\Scripts\python.exe" (
  REM Verify existing venv Python version is 3.10 or 3.11
  ".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2] in ((3,10),(3,11)) else 1)" >nul 2>nul
  if !errorlevel! neq 0 (
    echo [INFO] Existing .venv uses an incompatible Python version. Recreating...
    rmdir /s /q ".venv"
  )
)

if not exist ".venv\Scripts\python.exe" (
  %PY_CMD% -m venv .venv
  if !errorlevel! neq 0 (
    echo [ERROR] Failed to create virtual environment.
    echo Make sure the Python venv module is available.
    pause
    exit /b 1
  )
)

echo.
echo [INFO] Upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip setuptools wheel
if %errorlevel% neq 0 (
  echo [WARN] pip upgrade failed, continuing with existing pip...
)

echo.
echo [INFO] Installing dependencies from requirements.txt ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
  echo.
  echo [ERROR] Dependency installation failed.
  echo Common fixes:
  echo  - Make sure you are using Python 3.10 or 3.11 for MediaPipe
  echo  - Check your internet connection and try again
  echo  - Close this window, delete the .venv folder, and run setup.bat again
  echo.
  pause
  exit /b 1
)

echo.
echo [OK] Setup complete.
echo You can now run start.bat
echo.
pause
exit /b 0
