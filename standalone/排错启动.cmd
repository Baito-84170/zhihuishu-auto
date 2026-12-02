@echo off
rem ===========================================================================
rem  Verbose launcher: keeps the console open and shows the real traceback.
rem  Use this whenever the silent launcher does nothing at all.
rem  Pure ASCII on purpose: cmd.exe mis-decodes UTF-8 batch files.
rem ===========================================================================
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1

if not exist "runtime\python.exe" goto :broken

rem Strip the mark-of-the-web from the downloaded zip, otherwise Windows may
rem refuse to run python.exe before it prints anything.
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ^
 "Get-ChildItem -LiteralPath '%~dp0' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" 2>nul

echo ============================================================
echo  [1/2] environment self-check
echo ============================================================
"%~dp0runtime\python.exe" "%~dp0selfcheck.py"
echo.
echo ============================================================
echo  [2/2] starting the app in console mode
echo ============================================================
echo.
"%~dp0runtime\python.exe" "%~dp0zhs_desktop.py"
set RC=%errorlevel%
echo.
echo --- exited with code %RC% ---
pause
exit /b %RC%

:broken
echo.
echo   [!] runtime\python.exe not found.
echo       Unzip the WHOLE folder first, then run this file from inside it.
echo.
pause
exit /b 1
