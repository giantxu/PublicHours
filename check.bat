@echo off
setlocal
call "%~dp0run.bat" --check %*
set "result=%errorlevel%"
if "%~1"=="" pause
exit /b %result%
