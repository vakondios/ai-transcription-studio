@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "VENV_DIR=%SCRIPT_DIR%.venv"
set "ACTIVATE=%VENV_DIR%\Scripts\activate.bat"

if not exist "%ACTIVATE%" (
    echo Virtual environment not found. Run setup first:
    echo   py -3.12 -m venv .venv
    echo   .venv\Scripts\pip install -e ".[dev]"
    pause
    exit /b 1
)

call "%ACTIVATE%"

python -m transcription_studio

endlocal
