# Stop the background Telebrag process started by run.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root "telebrag.pid"

if (-not (Test-Path -LiteralPath $PidFile)) {
    Write-Host "No telebrag.pid found. Looking for python -m telebrag..."
    $found = Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -and $_.CommandLine -match 'python(?:\.exe)?\s+-m\s+telebrag' }
    if (-not $found) {
        Write-Host "Telebrag does not appear to be running."
        exit 0
    }
    foreach ($p in $found) {
        Stop-Process -Id $p.ProcessId -Force
        Write-Host "Stopped PID $($p.ProcessId)"
    }
    exit 0
}

$pidValue = [int](Get-Content -LiteralPath $PidFile | Select-Object -First 1)
$proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
if ($proc) {
    Stop-Process -Id $pidValue -Force
    Write-Host "Stopped Telebrag (PID $pidValue)"
} else {
    Write-Host "Process $pidValue not running (stale pid file)."
}
Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
