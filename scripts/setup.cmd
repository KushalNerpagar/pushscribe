@echo off
REM PushScribe setup: creates .venv and installs dependencies.
setlocal

set "PROJECT_ROOT=%~dp0.."
cd /d "%PROJECT_ROOT%"

echo [setup] Project root: %PROJECT_ROOT%

if not exist ".venv" (
    echo [setup] Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [setup] FAILED to create venv.
        exit /b 1
    )
) else (
    echo [setup] .venv already exists, skipping creation.
)

echo [setup] Upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [setup] FAILED to upgrade pip.
    exit /b 1
)

echo [setup] Installing requirements ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [setup] FAILED to install requirements.
    exit /b 1
)

echo [setup] Done. Run scripts\selftest.py to verify, or run-pushscribe.cmd to start.
endlocal
