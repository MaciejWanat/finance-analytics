@echo off
rem Starts the app on your own data (data\) and opens it in the browser.
title Finanse
cd /d "%~dp0"

if not exist ".venv\Scripts\fa.exe" (
    echo Brak srodowiska .venv - aplikacja nie jest zainstalowana w tym folderze.
    pause
    exit /b 1
)

rem Already running: only open the page.
netstat -ano -p TCP | findstr /r /c:":8501 .*LISTENING" >nul
if not errorlevel 1 (
    start "" "http://localhost:8501"
    exit /b 0
)

echo Aplikacja dziala, dopoki to okno jest otwarte. Zamknij je, aby ja wylaczyc.
echo.
".venv\Scripts\fa.exe" ui
if errorlevel 1 pause
