@echo off
setlocal
call "%~dp0run.bat" --verify %*
set "result=%errorlevel%"
if "%~1"=="" pause
exit /b %result%
