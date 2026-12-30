# Stop the background Telebrag process started by run.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root "telebrag.pid"

function Get-TelebragProcesses {
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match '(?i)python(?:\.exe)?["'']?\s+-m\s+telebrag(?:\s|$)'
        })
}

$found = Get-TelebragProcesses
if ($found.Count -eq 0) {
    if (Test-Path -LiteralPath $PidFile) {
        $pidValue = 0
        [void][int]::TryParse("$((Get-Content -LiteralPath $PidFile | Select-Object -First 1))", [ref]$pidValue)
        $other = $null
        if ($pidValue -gt 0) {
            $other = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
        }
        if ($other) {
            Write-Host "PID $pidValue is not Telebrag (stale pid file). Leaving that process alone."
        } else {
            Write-Host "Process $pidValue not running (stale pid file)."
        }
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    } else {
        Write-Host "Telebrag does not appear to be running."
    }
    exit 0
}

foreach ($p in $found) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped Telebrag (PID $($p.ProcessId))"
}
Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
