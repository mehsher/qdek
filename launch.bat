@echo off
cd /d "%~dp0"
if "%1"=="--console" (
    python main.py
) else (
    start "" pythonw main.py
)
