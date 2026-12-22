@echo off
setlocal
set "VENV_DIR=%LOCALAPPDATA%\PlexCurator\.venv"
set "APP_DIR=%~dp0"

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo Criando ambiente Python local em %VENV_DIR%...
    py -3.13 -m venv "%VENV_DIR%" 2>nul || py -m venv "%VENV_DIR%"
    "%VENV_DIR%\Scripts\pip.exe" install -r "%APP_DIR%requirements.txt"
)

cd /d "%APP_DIR%"
start "" "%VENV_DIR%\Scripts\pythonw.exe" "%APP_DIR%desktop.py"
