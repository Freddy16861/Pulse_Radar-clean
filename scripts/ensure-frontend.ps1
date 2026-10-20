# Rebuilds frontend/dist when it is missing or older than the frontend sources (start-server.bat runs this first).
$ErrorActionPreference = 'Stop'
$frontend = Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend'
$built = Join-Path $frontend 'dist\index.html'
$sources = @(Get-ChildItem -LiteralPath (Join-Path $frontend 'src') -Recurse -File) + @('index.html', 'package.json', 'package-lock.json', 'vite.config.ts', 'tsconfig.json' | ForEach-Object { Get-Item -LiteralPath (Join-Path $frontend $_) -ErrorAction SilentlyContinue })
$newest = ($sources | Where-Object { $_ } | Measure-Object -Property LastWriteTimeUtc -Maximum).Maximum
if ((Test-Path -LiteralPath $built) -and (Get-Item -LiteralPath $built).LastWriteTimeUtc -ge $newest) { exit 0 }
if (-not (Test-Path -LiteralPath (Join-Path $frontend 'node_modules'))) {
    Write-Host '[PulseRadar] 前端依赖未安装，请先按 README 运行 npm --prefix frontend ci。'
    exit 1
}
Write-Host '[PulseRadar] 前端源码比构建产物新，正在重新构建……'
npm --prefix $frontend run build
if ($LASTEXITCODE -ne 0) { Write-Host '[PulseRadar] 前端构建失败，请查看上面的输出。'; exit 1 }
