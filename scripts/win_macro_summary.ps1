#Requires -Version 5.1
<#
.SYNOPSIS
    Windows Task Scheduler wrapper — daily macro summary at 10 PM.
#>

$repo   = "C:\Users\Avneet\Documents\Projects\health-mcp"
$logDir = "C:\Users\Avneet\Documents\Trading Helper\task_logs"
$uv     = "C:\Users\Avneet\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\local-packages\Python311\Scripts\uv.exe"

if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

$logFile = Join-Path $logDir ("macro_summary_" + (Get-Date -Format "yyyyMMdd") + ".log")

Start-Transcript -Path $logFile -Append -NoClobber:$false

$env:HEALTH_DB_PATH      = "C:\Users\Avneet\Documents\Health Helper\health.db"
$env:TELEGRAM_BOT_TOKEN  = "REDACTED_TELEGRAM_BOT_TOKEN"
$env:TELEGRAM_CHAT_ID    = "REDACTED_TELEGRAM_CHAT_ID"

Set-Location $repo

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] DailyMacroSummary starting"

& $uv run python -c "from health_mcp.tools.notifications import send_daily_macro_summary; print(send_daily_macro_summary())"
$exitCode = $LASTEXITCODE

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Exited with code $exitCode"

Stop-Transcript
exit $exitCode
