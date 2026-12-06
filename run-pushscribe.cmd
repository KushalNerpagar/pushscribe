@echo off
REM Starts PushScribe with no console window (pythonw).
setlocal

set "PROJECT_ROOT=%~dp0"

if not exist "%PROJECT_ROOT%.venv\Scripts\pythonw.exe" (
    echo PushScribe .venv not found. Run scripts\setup.cmd first.
    pause
    exit /b 1
)

start "PushScribe" /D "%PROJECT_ROOT%" "%PROJECT_ROOT%.venv\Scripts\pythonw.exe" -m src.app

endlocal
