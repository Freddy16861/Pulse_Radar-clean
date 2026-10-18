$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Get-Command python,node,pi,agent-reach -ErrorAction SilentlyContinue | Select-Object Name,Source
& agent-reach doctor --json
& (Join-Path $projectRoot '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'audit.py')
Write-Host 'Pi model probe is optional: python scripts/audit.py --pi'
