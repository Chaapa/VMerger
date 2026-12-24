@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if exist "runtime\pythonw.exe" (
  start "" "runtime\pythonw.exe" -B -m scripts.launcher
  exit /b
)
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -B -m scripts.launcher
  exit /b
)
py -3.12 -B -m scripts.launcher
if errorlevel 1 (
  echo Check Python 3.12 x64 with Tk and the Visual Studio C++ tools.
  echo For setup instructions open docs\first-run.md or docs\first-run-ru.md.
  pause
  exit /b 1
)
