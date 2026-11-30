@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY="
where python >nul 2>&1
if not errorlevel 1 set "PY=python"
if not defined PY (
    where py >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo Python not found. Install Python 3.10+ and enable "Add python.exe to PATH".
    pause
    exit /b 1
)

%PY% "%~dp0main.py"
if errorlevel 1 pause
