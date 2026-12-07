# AirCopy - Windows installer (run from the repo root in PowerShell)
$ErrorActionPreference = "Stop"
$py = (Get-Command py -ErrorAction SilentlyContinue)
if (-not $py) { Write-Error "Python launcher 'py' not found. Install Python 3.12 from python.org first." }
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e ".[window]"
& .\.venv\Scripts\aircopy.exe setup
Write-Host ""
Write-Host "Done. Start AirCopy with:  .\.venv\Scripts\aircopy.exe --open"
Write-Host "When Windows Firewall asks, allow Python on PRIVATE networks."
