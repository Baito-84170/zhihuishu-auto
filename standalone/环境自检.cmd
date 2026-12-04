@echo off
rem ===========================================================================
rem  Environment self-check only. Writes selfcheck.log next to this file.
rem  Pure ASCII on purpose: cmd.exe mis-decodes UTF-8 batch files.
rem ===========================================================================
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if not exist "runtime\python.exe" goto :broken

rem Strip the mark-of-the-web from the downloaded zip.
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ^
 "Get-ChildItem -LiteralPath '.' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" 2>nul

"%~dp0runtime\python.exe" "%~dp0selfcheck.py"
set RC=%errorlevel%
echo.
pause
exit /b %RC%

:broken
echo.
echo   [!] runtime\python.exe not found.
echo       Unzip the WHOLE folder first, then run this file from inside it.
echo.
pause
exit /b 1
