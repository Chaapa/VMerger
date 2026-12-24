@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PY=py -3.12"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "runtime\python.exe" set "PY=runtime\python.exe"
%PY% -B -m scripts.install_music
if errorlevel 1 (
  echo Some songs could not be verified. Your other local music remains available.
  pause
  exit /b 1
)
pause
