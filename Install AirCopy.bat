@echo off
rem One-click AirCopy setup. Runs scripts\setup_windows.ps1 without changing your PowerShell policy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_windows.ps1"
echo.
pause
