@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    echo or run: winget install Python.Python.3.12
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

if not exist "venv\Scripts\pythonw.exe" (
    echo [INFO] First-time setup: creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

venv\Scripts\python.exe -c "import customtkinter, PIL, curl_cffi, yt_dlp" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing dependencies from requirements.txt...
    venv\Scripts\python.exe -m pip install --upgrade pip
    venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
    if not exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" (
        echo [WARNING] FFmpeg was not found. Merging HD video/audio or MP3 conversion requires FFmpeg.
        echo Install it anytime by running:
        echo     winget install Gyan.FFmpeg
        echo.
    )
)

start "" "venv\Scripts\pythonw.exe" "video_downloader.pyw"
endlocal
