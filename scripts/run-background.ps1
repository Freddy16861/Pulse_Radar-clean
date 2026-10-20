# Run at logon by the PulseRadar-Local task (install-startup.ps1). Goes through the same launcher as start-server.bat,
# so the process is recorded and stop-server.bat can stop it; no browser window at logon.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
& (Join-Path $PSScriptRoot 'ensure-frontend.ps1')
if ($LASTEXITCODE -ne 0) { exit 1 }
& (Join-Path $projectRoot '.project-launcher\server.ps1') -Action Start -NoBrowser
exit $LASTEXITCODE
