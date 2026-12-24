@echo off
rem Starts the app on synthetic demo data (data-demo\) and opens it in the browser.
title Finanse DEMO
cd /d "%~dp0"

if not exist ".venv\Scripts\fa.exe" (
    echo Brak srodowiska .venv - aplikacja nie jest zainstalowana w tym folderze.
    pause
    exit /b 1
)

rem Already running: only open the page.
netstat -ano -p TCP | findstr /r /c:":8502 .*LISTENING" >nul
if not errorlevel 1 (
    start "" "http://localhost:8502"
    exit /b 0
)

echo Wersja DEMO na zmyslonych danych. Zamknij to okno, aby ja wylaczyc.
echo.
rem "fa demo" recreates the demo files, so use it only when there are none yet.
if exist "data-demo\finance.db" (
    set "FA_DATA_DIR=%~dp0data-demo"
    ".venv\Scripts\fa.exe" ui --port 8502
) else (
    ".venv\Scripts\fa.exe" demo --port 8502
)
if errorlevel 1 pause
