@echo off
setlocal EnableExtensions

cd /d "%~dp0"

echo ==========================================
echo   GestureOS - Starting
echo ==========================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Virtual environment not found.
  echo Please run setup.bat first.
  echo.
  pause
  exit /b 1
)

echo [INFO] Launching GestureOS...
".venv\Scripts\python.exe" main.py
set "EXIT_CODE=%errorlevel%"

if not "%EXIT_CODE%"=="0" (
  echo.
  echo [ERROR] GestureOS exited with code %EXIT_CODE%.
  echo Check the message above for details.
  echo.
  pause
)

exit /b %EXIT_CODE%
