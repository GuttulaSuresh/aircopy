# AirCopy - one-click Windows setup.
# Finds (or installs) Python 3.12, creates .venv, installs AirCopy, runs `aircopy setup`,
# then a dry run with two demo devices that stay on this laptop (no network, no firewall prompt).
# Everything is written to install-log.txt next to this project. Undo: delete the .venv folder.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
$env:PYTHONUTF8 = "1"
Start-Transcript -Path (Join-Path $root "install-log.txt") -Force | Out-Null

function Step($n, $text) { Write-Host ""; Write-Host "[$n] $text" -ForegroundColor Cyan }

function Find-Python {
    foreach ($v in "3.12", "3.11") {
        try {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    foreach ($d in "Python312", "Python311") {
        $p = Join-Path $env:LOCALAPPDATA "Programs\Python\$d\python.exe"
        if (Test-Path $p) { return $p }
    }
    return $null
}

try {
    Step 1 "Looking for Python 3.12 or 3.11"
    $python = Find-Python
    if (-not $python) {
        Write-Host "Not found. Installing Python 3.12 for this user with winget (a few minutes)..."
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
        $python = Find-Python
        if (-not $python) { throw "Python 3.12 could not be installed automatically. Install it from python.org (tick 'Add python.exe to PATH') and run this again." }
    }
    Write-Host "Using $python"

    Step 2 "Creating the private environment (.venv)"
    if (-not (Test-Path ".venv\Scripts\python.exe")) { & $python -m venv .venv; if ($LASTEXITCODE) { throw "venv creation failed" } }
    $vpy = Join-Path $root ".venv\Scripts\python.exe"
    $aircopy = Join-Path $root ".venv\Scripts\aircopy.exe"

    Step 3 "Installing AirCopy and its libraries (several minutes the first time)"
    & $vpy -m pip install --upgrade pip --quiet
    & $vpy -m pip install -e .
    if ($LASTEXITCODE) { throw "pip install failed - see the messages above" }

    Step 4 "Downloading the hand model and testing the camera"
    & $aircopy setup
    if ($LASTEXITCODE) { Write-Host "Setup reported a problem (often the camera is busy). Gestures need it; the rest works." -ForegroundColor Yellow }

    Step 5 "Dry run: two demo devices on this laptop"
    $procs = @()
    $demos = @(@{n = "A"; peer = 48800; local = 48801 }, @{n = "B"; peer = 48810; local = 48811 })
    foreach ($d in $demos) {
        $env:AIRCOPY_HOME = Join-Path $env:TEMP ("aircopy-demo-" + $d.n)
        $procs += Start-Process -FilePath $aircopy -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $env:TEMP ("aircopy-demo-" + $d.n + ".log")) `
            -RedirectStandardError (Join-Path $env:TEMP ("aircopy-demo-" + $d.n + ".err")) `
            -ArgumentList @("--name", $d.n, "--peer-port", $d.peer, "--local-port", $d.local, "--bind", "127.0.0.1", "--no-discovery", "--clipboard", "memory", "--no-camera", "--no-overlay", "--dev")
    }
    Remove-Item Env:AIRCOPY_HOME
    try {
        $A = "http://127.0.0.1:48801"; $B = "http://127.0.0.1:48811"
        $h = @{ "X-AirCopy" = "1" }; $ct = "application/json"
        $deadline = (Get-Date).AddSeconds(60)
        while ($true) {
            try { Invoke-RestMethod "$A/api/state" -TimeoutSec 2 | Out-Null; Invoke-RestMethod "$B/api/state" -TimeoutSec 2 | Out-Null; break }
            catch { if ((Get-Date) -gt $deadline) { throw "demo devices did not start (see %TEMP%\aircopy-demo-A.err)" }; Start-Sleep 1 }
        }
        $code = (Invoke-RestMethod -Method Post -Uri "$A/api/pair/open" -Headers $h -ContentType $ct -Body '{}').code
        $pair = Invoke-RestMethod -Method Post -Uri "$B/api/pair/join" -Headers $h -ContentType $ct -Body (@{ host = "127.0.0.1"; port = 48800; code = $code } | ConvertTo-Json)
        Write-Host ("Paired demo B with " + $pair.name + ", safety number " + $pair.safety_number)
        Start-Sleep 2
        Invoke-RestMethod -Method Post -Uri "$A/api/debug/clipboard" -Headers $h -ContentType $ct -Body '{"text":"hello from dry run"}' | Out-Null
        $grab = Invoke-RestMethod -Method Post -Uri "$A/api/grab" -Headers $h -ContentType $ct -Body '{}'
        if (-not $grab.ok) { throw "grab failed: $($grab.reason)" }
        Start-Sleep 1
        $drop = Invoke-RestMethod -Method Post -Uri "$B/api/drop" -Headers $h -ContentType $ct -Body '{}'
        $got = (Invoke-RestMethod "$B/api/debug/clipboard").item.text
        if ($drop.ok -and $got -eq "hello from dry run") { Write-Host "DRY RUN PASSED: 'hello from dry run' went from demo A to demo B." -ForegroundColor Green }
        else { throw "dry run failed: B received '$got'" }
    } finally {
        $procs | ForEach-Object { try { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue } catch {} }
    }

    Step 6 "Creating 'Start AirCopy.bat'"
    Set-Content -Path (Join-Path $root "Start AirCopy.bat") -Encoding ASCII -Value "@echo off`r`ncd /d `"%~dp0`"`r`n`".venv\Scripts\aircopy.exe`" --open`r`npause"
    Write-Host ""
    Write-Host "SETUP COMPLETE. Double-click 'Start AirCopy.bat' to run AirCopy." -ForegroundColor Green
    Write-Host "On the first start, Windows Firewall asks about Python: tick 'Private networks' and click Allow."
}
catch {
    Write-Host ""
    Write-Host ("SETUP FAILED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host "The full log is in install-log.txt in the aircopy folder."
}
finally {
    Stop-Transcript | Out-Null
}
