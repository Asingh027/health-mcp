#Requires -Version 5.1
<#
.SYNOPSIS
    Windows Task Scheduler wrapper — weekly body comp summary every Sunday 6:15 PM.
#>

$repo   = "C:\Users\Avneet\Documents\Projects\health-mcp"
$logDir = "C:\Users\Avneet\Documents\Trading Helper\task_logs"
$uv     = "C:\Users\Avneet\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\local-packages\Python311\Scripts\uv.exe"

if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

$logFile = Join-Path $logDir ("body_comp_" + (Get-Date -Format "yyyyMMdd") + ".log")

Start-Transcript -Path $logFile -Append -NoClobber:$false

$env:HEALTH_DB_PATH = "C:\Users\Avneet\Documents\Health Helper\health.db"

# Telegram credentials live in a gitignored secrets file (must set $env:TELEGRAM_BOT_TOKEN, $env:TELEGRAM_CHAT_ID).
$secretsFile = "C:\Users\Avneet\Documents\Health Helper\telegram_secrets.ps1"
if (-not (Test-Path $secretsFile)) {
    throw "Telegram secrets file not found: $secretsFile"
}
. $secretsFile

Set-Location $repo

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] WeeklyBodyComp starting"

& $uv run python -c "from health_mcp.tools.notifications import send_weekly_body_comp; print(send_weekly_body_comp())"
$exitCode = $LASTEXITCODE

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Exited with code $exitCode"

Stop-Transcript
exit $exitCode
