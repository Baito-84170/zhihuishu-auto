@echo off
rem ===========================================================================
rem  Pure ASCII on purpose: cmd.exe mis-decodes UTF-8 batch files, so this
rem  script never spells a Chinese file name inline. It lets `dir` print the
rem  real names instead - cmd renders those correctly whatever the encoding.
rem  Silent launcher: the console window is meant to vanish instantly.
rem ===========================================================================
cd /d "%~dp0"

if not exist "runtime\pythonw.exe" goto :broken

rem Strip the mark-of-the-web inherited from the downloaded zip. A blocked
rem pythonw.exe is stopped by SmartScreen before it ever runs, which looks
rem exactly like "nothing happens". Idempotent and quiet.
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ^
 "Get-ChildItem -LiteralPath '.' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" 2>nul

rem Do NOT `del *.log` here. That used to wipe the run log on every launch,
rem leaving only the last few lines - exactly when we needed the history.
rem Log rotation is the app's job (see rlog in zhs_desktop.py).
start "" /normal "%~dp0runtime\pythonw.exe" "%~dp0zhs_desktop.py"

rem Give the app a couple of seconds, then check it is still alive. If it died,
rem the app itself already popped a message box with the reason - this only adds
rem a nudge towards the verbose launcher.
echo   Starting, please wait ...
timeout /t 3 /nobreak >nul
tasklist /fi "imagename eq pythonw.exe" 2>nul | find /i "pythonw.exe" >nul
if errorlevel 1 goto :dead
exit /b 0

:dead
echo.
echo   [!] The app did not stay running.
echo.
if exist "runtime\python.exe" (
    echo   Running the environment self-check now, please wait ...
    echo --------------------------------------------------------------
    "%~dp0runtime\python.exe" "%~dp0selfcheck.py"
    echo --------------------------------------------------------------
)
echo.
echo   Logs written in this folder:
dir /b *.log 2>nul
echo.
echo   .cmd files in this folder - double-click the troubleshooting one:
dir /b *.cmd 2>nul
echo.
pause
exit /b 1

:broken
echo.
echo   [!] runtime\pythonw.exe not found.
echo       Unzip the WHOLE folder first, then run this file from inside it.
echo.
pause
exit /b 1
