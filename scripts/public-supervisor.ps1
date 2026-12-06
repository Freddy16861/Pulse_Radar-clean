$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$log = Join-Path $root '.local-server\public-supervisor.log'
while ($true) {
    try {
        $healthy = $false
        try { $healthy = (Invoke-RestMethod 'http://127.0.0.1:8765/api/health' -TimeoutSec 3).app -eq 'PulseRadar' } catch {}
        if (-not $healthy) {
            & (Join-Path $PSScriptRoot 'run-background.ps1')
            if ($LASTEXITCODE -ne 0) { throw 'Local backend startup failed.' }
        }
        & (Join-Path $PSScriptRoot 'public-tunnel.ps1') -Action Start | Out-Null
    } catch {
        Add-Content -LiteralPath $log -Value ((Get-Date -Format o) + ' Service recovery failed; retrying in 20 seconds.')
    }
    Start-Sleep -Seconds 20
}
