# Stops PulseRadar the way stop-server.bat does: only recorded, verified processes and their children.
$projectRoot = Split-Path -Parent $PSScriptRoot
& (Join-Path $projectRoot '.project-launcher\server.ps1') -Action Stop
exit $LASTEXITCODE
