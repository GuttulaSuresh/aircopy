# AirCopy - update an existing install in place (keeps .venv, settings and pairings).
# Adds the screen-edge drop panel library and removes the duplicate OpenCV build.
# Log: update-log.txt next to the project. Undo: restore the backup folder and run this again.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
$env:PYTHONUTF8 = "1"
Start-Transcript -Path (Join-Path $root "update-log.txt") -Force | Out-Null
try {
    $vpy = Join-Path $root ".venv\Scripts\python.exe"
    if (-not (Test-Path $vpy)) { throw "No .venv here. Run 'Install AirCopy.bat' instead." }
    Write-Host "[1] Stopping AirCopy if it is running"
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='aircopy.exe'" |
        Where-Object { $_.CommandLine -match "aircopy" -and $_.CommandLine -notmatch "update_windows" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "[2] Removing the duplicate OpenCV build (both builds share files, so both come out first)"
    & $vpy -m pip uninstall -y opencv-python opencv-contrib-python
    Write-Host "[3] Installing the update (adds tkinterdnd2, restores one OpenCV build)"
    & $vpy -m pip install -e .
    if ($LASTEXITCODE) { throw "pip install failed - see above" }
    Write-Host "[4] Checking the install"
    & $vpy -c "import cv2, mediapipe, tkinterdnd2, tkinter; print('cv2', cv2.__version__, '| mediapipe', mediapipe.__version__, '| drop panel library OK')"
    if ($LASTEXITCODE) { throw "check failed" }
    Write-Host ""
    Write-Host "UPDATE COMPLETE. Double-click 'Start AirCopy.bat'." -ForegroundColor Green
} catch {
    Write-Host ("UPDATE FAILED: " + $_.Exception.Message) -ForegroundColor Red
} finally { Stop-Transcript | Out-Null }
