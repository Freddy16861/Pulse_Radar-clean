$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $projectRoot 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
# A held OS file lock in the app rejects duplicate workers.
Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.main:app','--app-dir',('"' + (Join-Path $projectRoot 'backend') + '"'),'--host','127.0.0.1','--port','8765','--workers','1') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'server.stdout.log') -RedirectStandardError (Join-Path $logDir 'server.stderr.log') | Out-Null
