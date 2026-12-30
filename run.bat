@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist "%~dp0.venv\Scripts\python.exe" (
    call "%~dp0install.bat" auto
    if errorlevel 1 exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0launch.py" %*
set "result=%errorlevel%"
if "%~1"=="" pause
exit /b %result%
