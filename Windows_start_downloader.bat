@echo off
title STU Media Downloader
cd /d "%~dp0"

echo ==================================================
echo ⚡ STU Media Downloader
echo ==================================================

set "VENV_PYTHON=backend\venv\Scripts\python.exe"
if exist "%VENV_PYTHON%" (
    "%VENV_PYTHON%" -c "import sys" >nul 2>&1
    if not errorlevel 1 goto venv_ready
)

if exist "backend\venv" (
    echo ⚠️ Existing virtual environment is not usable on this computer. Recreating it...
    rmdir /s /q "backend\venv"
)

(
    echo 📦 Initializing virtual environment...
    python -m venv backend\venv
    call backend\venv\Scripts\activate
    pip install --upgrade pip
    pip install -r backend\requirements.txt
)

:venv_ready
call backend\venv\Scripts\activate

echo 🔍 Checking for yt-dlp updates (yt-dlp -U)...
backend\venv\Scripts\yt-dlp.exe -U

echo 🚀 Starting backend server on http://127.0.0.1:5000 ...

set "MODE_FLAG=--prod"
if "%~1"=="--dev" (
    set "MODE_FLAG="
    echo ⚙️ Launching in Development Mode (debug=True)...
)
if "%~1"=="--bg" (
    echo ⚡ Launching STU Media Downloader in background...
    if exist "backend\venv\Scripts\pythonw.exe" (
        start "" "backend\venv\Scripts\pythonw.exe" backend\app.py --prod
    ) else (
        start /b backend\venv\Scripts\python.exe backend\app.py --prod > nul 2>&1
    )
    echo ✅ Started in background on http://127.0.0.1:5000
    exit /b 0
)

:: [Default] Production Mode — Fast, multi-threaded WSGI server via Waitress (No dev warnings)
backend\venv\Scripts\python.exe backend\app.py %MODE_FLAG%

:: [Optional] Development Mode (Auto-reloads on file save)
:: backend\venv\Scripts\python.exe backend\app.py

pause
