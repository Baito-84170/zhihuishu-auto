@echo off
rem ===========================================================================
rem  Pure ASCII on purpose (cmd.exe mis-decodes UTF-8 batch files).
rem  Creates a desktop + Start Menu shortcut for this folder.
rem ===========================================================================
cd /d "%~dp0"

if not exist "runtime\python.exe" goto :broken

echo.
echo   Creating shortcuts, please wait ...
echo.

"%~dp0runtime\python.exe" "%~dp0make_shortcut.py"
echo.
pause
exit /b 0

:broken
echo.
echo   [!] runtime\python.exe not found.
echo       Unzip the WHOLE folder first, then run this file from inside it.
echo.
pause
exit /b 1
