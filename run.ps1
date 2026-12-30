# Start Telebrag in the background (detached). Logs to logs/telebrag.out.log and logs/telebrag.err.log
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Get-TelebragProcesses {
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match '(?i)python(?:\.exe)?["'']?\s+-m\s+telebrag(?:\s|$)'
        })
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Error "Missing .venv. Create it with: python -m venv .venv && .\.venv\Scripts\pip install -r requirements.txt"
}

if (-not (Test-Path -LiteralPath (Join-Path $Root ".env"))) {
    Write-Error "Missing .env. Copy .env.example to .env and set BOT_TOKEN."
}

$Logs = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$OutLog = Join-Path $Logs "telebrag.out.log"
$ErrLog = Join-Path $Logs "telebrag.err.log"
$PidFile = Join-Path $Root "telebrag.pid"

$running = Get-TelebragProcesses
if (Test-Path -LiteralPath $PidFile) {
    $existingText = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    $existingPid = 0
    if (-not [int]::TryParse("$existingText", [ref]$existingPid)) {
        $existingPid = 0
    }
    $pidIsBot = $false
    if ($existingPid -gt 0) {
        foreach ($p in $running) {
            if ($p.ProcessId -eq $existingPid) { $pidIsBot = $true; break }
        }
    }
    if (-not $pidIsBot) {
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    }
}

if ($running.Count -gt 0) {
    $keepPid = [int]$running[0].ProcessId
    foreach ($p in $running) {
        if ((Test-Path -LiteralPath $PidFile) -and ([int](Get-Content -LiteralPath $PidFile | Select-Object -First 1) -eq $p.ProcessId)) {
            $keepPid = [int]$p.ProcessId
            break
        }
    }
    if (-not (Test-Path -LiteralPath $PidFile)) {
        $keepPid | Set-Content -LiteralPath $PidFile
    }
    Write-Host "Telebrag already running (PID $keepPid)."
    exit 0
}

# Fresh log section marker (do not print secrets)
Add-Content -LiteralPath $OutLog -Value "`n==== start $(Get-Date -Format o) ===="
Add-Content -LiteralPath $ErrLog -Value "`n==== start $(Get-Date -Format o) ===="

$proc = Start-Process -FilePath $Python `
    -ArgumentList "-m", "telebrag" `
    -WorkingDirectory $Root `
    -RedirectStandardOutput $OutLog `
    -RedirectStandardError $ErrLog `
    -WindowStyle Hidden `
    -PassThru

$proc.Id | Set-Content -LiteralPath $PidFile
Write-Host "Started Telebrag (PID $($proc.Id))."
Write-Host "Logs: $OutLog / $ErrLog"
Write-Host "The bot only runs while this PC is on and this process is alive."
