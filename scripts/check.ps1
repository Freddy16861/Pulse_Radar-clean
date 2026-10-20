# One command for every local check: lint, backend tests, frontend types and tests. Also run by .githooks/pre-commit.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
function Step($name, [scriptblock]$run) {
    Write-Host "== $name"
    & $run
    if ($LASTEXITCODE -ne 0) { Write-Host "[检查失败] $name" -ForegroundColor Red; exit 1 }
}
Push-Location $root
try {
    Step 'ruff' { & $python -m ruff check --config backend/pyproject.toml backend scripts }
    Step 'pytest' { & $python -m pytest -c backend/pyproject.toml backend/tests -q }
    Push-Location (Join-Path $root 'frontend')
    try {
        Step 'tsc' { npx tsc -p . --noEmit }
        Step 'vitest' { npm test --silent }
    } finally { Pop-Location }
    Write-Host '全部检查通过。' -ForegroundColor Green
} finally { Pop-Location }
