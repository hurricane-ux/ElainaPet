@echo off
rem One-click launcher for Elaina Pet (ASCII only on purpose).
cd /d %~dp0
where python >nul 2>nul
if errorlevel 1 (
    echo [!] Python not found. Please install Python 3 first.
    echo     Download: https://www.python.org/downloads/
    echo     IMPORTANT: check "Add Python to PATH" when installing.
    pause
    exit /b 1
)
python -c "import pygame, requests, winotify, PIL, schedule, win32com.client" >nul 2>nul
if errorlevel 1 (
    echo First run: installing dependencies, please wait 1-2 minutes...
    python -m pip install -r requirements.txt
)
echo Starting Elaina Pet...
python reminder.py --pet
if errorlevel 1 pause
