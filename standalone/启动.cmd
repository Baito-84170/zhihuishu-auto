@echo off
rem ============================================================
rem  Launch the desktop UI with your installed Python.
rem  Works even when Smart App Control blocks the unsigned exe.
rem  (Pure ASCII on purpose: cmd.exe mis-reads UTF-8 batch files.)
rem ============================================================
cd /d "%~dp0"

where pythonw >nul 2>nul
if errorlevel 1 goto :nopy

start "" pythonw "%~dp0zhs_desktop.py"
exit /b 0

:nopy
echo.
echo  [!] pythonw not found in PATH.
echo      Install Python 3.10+ or run:  python zhs_desktop.py
echo.
pause
exit /b 1
