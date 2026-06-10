@echo off
title Doubao Image Optimizer
cd /d "%~dp0"

echo ========================================
echo   Doubao Image Optimizer
echo ========================================
echo.

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo Please install Python 3.9+ from: https://www.python.org/downloads/
    echo Make sure "Add Python to PATH" is checked during installation.
    pause
    exit /b 1
)

:: Check Python version (must be 3.9+)
python -c "import sys; exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.9+ required.
    python --version
    echo Please upgrade from: https://www.python.org/downloads/
    pause
    exit /b 1
)

python --version

:: Create virtual environment if missing
if not exist ".venv\Scripts\activate.bat" (
    echo.
    echo Creating virtual environment...
    python -m venv .venv
)

:: Activate virtual environment
call ".venv\Scripts\activate.bat" >nul 2>&1

:: Install dependencies
echo.
echo Installing dependencies...
pip install -q -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

echo.
echo Starting server...
echo Open http://localhost:8080 in your browser
echo.
start http://localhost:8080

python -m uvicorn app:app --host 0.0.0.0 --port 8080 --log-level info

echo.
echo Server stopped.
pause
