# Start Telebrag in the background (detached). Logs to logs/telebrag.out.log and logs/telebrag.err.log
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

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

if (Test-Path -LiteralPath $PidFile) {
    $existing = Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue
    if ($existing -and (Get-Process -Id ([int]$existing) -ErrorAction SilentlyContinue)) {
        Write-Host "Telebrag already running (PID $existing). Stop it first with .\stop.ps1"
        exit 1
    }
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
