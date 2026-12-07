@echo off
rem Update AirCopy in place. Runs scripts\update_windows.ps1 without changing your PowerShell policy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\update_windows.ps1"
echo.
pause
