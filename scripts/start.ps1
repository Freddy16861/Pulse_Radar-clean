param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw '请先按 README 安装项目依赖。' }
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\dist\index.html'))) { throw '请先运行 npm --prefix frontend run build。' }
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8765' }
Push-Location (Join-Path $projectRoot 'backend')
try { & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --workers 1 }
finally { Pop-Location }
