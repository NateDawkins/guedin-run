@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Environnement absent. Consulter README.md.
    exit /b 2
)
"%~dp0.venv\Scripts\python.exe" "%~dp0garmin_import.py" %*
exit /b %errorlevel%
