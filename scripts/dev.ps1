$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Write-Host '在另一个终端运行 npm --prefix frontend run dev。后端仅监听本机。'
Push-Location (Join-Path $projectRoot 'backend')
try { & (Join-Path $projectRoot '.venv\Scripts\python.exe') -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --workers 1 }
finally { Pop-Location }
