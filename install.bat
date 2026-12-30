@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3,11))" || goto fail
%PY% -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv\Scripts\python.exe -m playwright install chromium || goto fail
echo Installation complete.
popd
if "%~1"=="" pause
exit /b 0
:fail
echo Installation failed. Check Python 3.11+ and your network.
popd
if "%~1"=="" pause
exit /b 1
