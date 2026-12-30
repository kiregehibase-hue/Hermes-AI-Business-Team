@echo off
setlocal
set "PROJECT=%~dp0"
set "PYTHON=%LOCALAPPDATA%\hermes\installs\2e0a8ac5624924fd\environments\4d23de7cd25b4e1194cf6351e29bcee8\venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo ERROR: Managed Hermes Python was not found.
    exit /b 2
)

set "PYTHONPATH=%PROJECT%src"
"%PYTHON%" -W error -m master %*
exit /b %ERRORLEVEL%
