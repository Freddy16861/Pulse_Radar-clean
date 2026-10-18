$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$expectedPython = (Join-Path $projectRoot '.venv\Scripts\python.exe')
$processes = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and $_.ExecutablePath -eq $expectedPython -and
    $_.CommandLine -match 'uvicorn' -and $_.CommandLine -match 'app.main:app' -and
    $_.CommandLine -match '8765'
}
foreach ($process in $processes) { Stop-Process -Id $process.ProcessId }
Write-Host 'PulseRadar stopped. Login startup remains registered.'
