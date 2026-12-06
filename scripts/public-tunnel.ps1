param([ValidateSet('Start','Stop','Status','Prepare')][string]$Action = 'Start')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root '.local-server'
$stateFile = Join-Path $runtime 'public-processes.json'
$tokenFile = Join-Path $runtime 'tunnel-token.txt'
$cloudflared = Join-Path $runtime 'tools\cloudflared.exe'

function Get-Owned($record) {
    if (-not $record.id -or -not $record.ticks -or -not $record.commandLine) { return $null }
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.ticks) {
        $native = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $record.id)
        if ($native.CommandLine -ceq $record.commandLine) { return $process }
    }
    return $null
}

$records = @()
if (Test-Path -LiteralPath $stateFile) {
    $loaded = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    foreach ($entry in $loaded) {
        if ($entry.id -and $entry.name -and $entry.ticks -and $entry.commandLine) { $records += $entry }
    }
}
if ($Action -eq 'Status') {
    foreach ($record in $records) { Write-Output ($record.name + ': ' + [bool](Get-Owned $record)) }
    exit
}
if ($Action -eq 'Stop') {
    foreach ($record in $records) { $process = Get-Owned $record; if ($process) { Stop-Process -Id $process.Id -Force } }
    Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
    Write-Output '公网入口已停止。本机服务继续运行。'
    exit
}

$health = Invoke-RestMethod 'http://127.0.0.1:8765/api/health'
if ($health.app -ne 'PulseRadar') { throw '本机 PulseRadar 服务未就绪。' }

function Start-Owned([string]$name, [string]$file, [string[]]$arguments) {
    $existing = $records | Where-Object { $_.name -eq $name } | Select-Object -First 1
    if ($existing -and (Get-Owned $existing)) { return }
    if ($name -eq 'gateway' -and (Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue)) {
        throw '8766 端口已被未记录的进程占用；未启动公网入口。'
    }
    $process = Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime ($name + '.stdout.log')) -RedirectStandardError (Join-Path $runtime ($name + '.stderr.log'))
    Start-Sleep -Milliseconds 600
    $process.Refresh()
    if ($process.HasExited) { throw ($name + ' 启动失败，请查看 .local-server 中对应日志。') }
    $native = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $process.Id)
    $script:records = @($records | Where-Object { $_.name -ne $name }) + @{ name=$name; id=$process.Id; ticks=$process.StartTime.ToUniversalTime().Ticks.ToString(); commandLine=$native.CommandLine }
    ConvertTo-Json -InputObject @($script:records) | Set-Content -LiteralPath $stateFile -Encoding UTF8
}

Start-Owned 'gateway' (Join-Path $root '.venv\Scripts\python.exe') @('-m','uvicorn','app.public_gateway:app','--app-dir',('"' + (Join-Path $root 'backend') + '"'),'--host','127.0.0.1','--port','8766','--no-proxy-headers')
$ready = $false
for ($attempt=0; $attempt -lt 15; $attempt++) {
    try { $check = Invoke-RestMethod 'http://127.0.0.1:8766/api/health'; if ($check.app -eq 'PulseRadar-Public' -and $check.read_only) { $ready=$true; break } } catch {}
    Start-Sleep -Milliseconds 300
}
if (-not $ready) { throw '只读入口未通过健康检查，未启动隧道。' }
if ($Action -eq 'Prepare') { Write-Output '只读入口已启动：http://127.0.0.1:8766'; exit }
if (-not (Test-Path -LiteralPath $tokenFile)) { throw '请先将 Cloudflare Token 保存到 .local-server\tunnel-token.txt。' }
$raw = [IO.File]::ReadAllText($tokenFile).Trim()
# Accept either the token alone or the dashboard's complete service-install command.
$token = [regex]::Match($raw, '(?:^|\s)(eyJ[A-Za-z0-9_+/.=-]+)\s*$').Groups[1].Value
if (-not $token) { throw '文件中没有有效的 Tunnel Token；请重新复制 Cloudflare 安装命令。' }
[IO.File]::WriteAllText($tokenFile, $token, (New-Object Text.UTF8Encoding($false)))
$raw = $null; $token = $null
Start-Owned 'tunnel' $cloudflared @('tunnel','--no-autoupdate','run','--token-file',('"' + $tokenFile + '"'))
Write-Output '公网只读入口与隧道进程已启动。Cloudflare 的源站必须填写 http://127.0.0.1:8766。'
