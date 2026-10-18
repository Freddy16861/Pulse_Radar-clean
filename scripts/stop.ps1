$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$expectedPython = (Join-Path $projectRoot '.venv\Scripts\python.exe')
$processes = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and $_.ExecutablePath -eq $expectedPython -and
    $_.CommandLine -match 'uvicorn' -and $_.CommandLine -match 'app.main:app' -and
    $_.CommandLine -match '8765'
}
foreach ($process in $processes) { Stop-Process -Id $process.ProcessId }
# Headless Chrome a scan may have left on the dedicated profile; a login window (not headless) is left alone.
$profileDir = Join-Path $projectRoot 'data\browser-profile'
Get-CimInstance Win32_Process -Filter "name='chrome.exe'" | Where-Object {
    $_.CommandLine -like "*$profileDir*" -and $_.CommandLine -match '--headless'
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host 'PulseRadar stopped. Login startup remains registered.'
