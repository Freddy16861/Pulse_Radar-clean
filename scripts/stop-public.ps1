$ErrorActionPreference = 'Stop'
if (Get-ScheduledTask -TaskName 'PulseRadar-Public' -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName 'PulseRadar-Public'
}
& (Join-Path $PSScriptRoot 'public-tunnel.ps1') -Action Stop
