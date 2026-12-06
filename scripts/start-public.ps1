$ErrorActionPreference = 'Stop'
if (Get-ScheduledTask -TaskName 'PulseRadar-Public' -ErrorAction SilentlyContinue) {
    Start-ScheduledTask -TaskName 'PulseRadar-Public'
    Write-Output 'PulseRadar-Public started via Windows Task Scheduler.'
    exit 0
}
& (Join-Path $PSScriptRoot 'run-background.ps1')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot 'public-tunnel.ps1') -Action Start
