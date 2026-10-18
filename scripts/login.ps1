# Opens the dedicated PulseRadar Chrome profile in a normal (non-automated) window for signing in.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$profileDir = Join-Path $projectRoot 'data\browser-profile'
if (-not (Test-Path $chrome)) {
    Write-Host "[PulseRadar] 未找到 Google Chrome：$chrome"
    exit 1
}
# A scan may be reading with this profile right now; Chrome allows one instance per profile.
$busy = Get-CimInstance Win32_Process -Filter "name='chrome.exe'" | Where-Object {
    $_.CommandLine -like "*$profileDir*" -and $_.CommandLine -match '--headless'
}
if ($busy) {
    Write-Host '[PulseRadar] 正在扫描，专用浏览器被占用，请一两分钟后再试。'
    exit 1
}
Write-Host '[PulseRadar] 正在打开专用浏览器（与日常 Chrome 分开）。'
Write-Host '请在打开的页面里登录 Instagram、Facebook、TikTok 专用账号（TikTok 建议用手机扫码登录）。'
Write-Host '登录完关闭整个窗口即可；之后的扫描会在后台复用这个登录状态。'
Start-Process -FilePath $chrome -ArgumentList @("--user-data-dir=`"$profileDir`"", '--no-first-run', '--disable-background-mode',
    'https://www.instagram.com/accounts/login/', 'https://www.facebook.com/login/', 'https://www.tiktok.com/login')
