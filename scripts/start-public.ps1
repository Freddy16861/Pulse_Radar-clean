$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'run-background.ps1')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot 'public-tunnel.ps1') -Action Start
