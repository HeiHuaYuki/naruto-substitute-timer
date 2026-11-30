@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Prefer pythonw from PATH, then the py launcher.
set "PYW="
where pythonw >nul 2>&1
if not errorlevel 1 set "PYW=pythonw"
if not defined PYW (
    where py >nul 2>&1
    if not errorlevel 1 set "PYW=py -3w"
)
if not defined PYW (
    echo Python not found. Install Python 3.10+ and enable "Add python.exe to PATH".
    pause
    exit /b 1
)

start "" %PYW% "%~dp0main.py"
