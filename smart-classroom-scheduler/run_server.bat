@echo off
cd /d "%~dp0"
echo Starting Smart Scheduler backend...
echo Folder: %CD%
python backend\server.py
if errorlevel 1 (
  echo.
  echo If "python" failed, try: py backend\server.py
  pause
)
