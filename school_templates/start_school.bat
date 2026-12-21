@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto launch
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 -m venv .venv
if errorlevel 1 goto failed
goto launch
:use_python
python -m venv .venv
if errorlevel 1 goto failed
:launch
".venv\Scripts\python.exe" launch_school.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo The school app could not start. Install Python 3.11 or newer and check your internet connection.
pause
exit /b 1
