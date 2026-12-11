
@echo off
setlocal
cd /d "%~dp0"
set "APP_PORT=8519"
set "NOBLES_LOCAL_SETUP=1"
set "APP_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%APP_PYTHON%" set "APP_PYTHON=%~dp0..\venv\Scripts\python.exe"
if not exist "%APP_PYTHON%" (
    echo Python environment not found.
    echo See README.md to create .venv and install requirements.
    pause
    exit /b 1
)
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %APP_PORT% -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    start "Nobles Academic Suite engine" /min "%APP_PYTHON%" -m streamlit run app.py --server.headless true --server.address 127.0.0.1 --server.port %APP_PORT%
)
for /l %%i in (1,1,45) do (
    powershell -NoProfile -Command "try { $response = Invoke-WebRequest -Uri 'http://127.0.0.1:%APP_PORT%/' -UseBasicParsing -TimeoutSec 2; if ($response.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
    if not errorlevel 1 goto app_ready
    timeout /t 1 /nobreak >nul
)
echo Nobles Academic Suite did not respond while starting.
echo Check that Python and the packages in requirements.txt are installed.
pause
exit /b 1

:app_ready
start "" "http://127.0.0.1:%APP_PORT%/"
