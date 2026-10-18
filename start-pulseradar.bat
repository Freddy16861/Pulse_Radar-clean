@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title PulseRadar
set "URL=http://127.0.0.1:8765"

rem Already running: just open the browser.
curl.exe -sf -o nul -m 2 "%URL%/api/health" && goto open

if not exist ".venv\Scripts\python.exe" (
  echo [PulseRadar] 未找到 .venv，请先按 README 安装依赖。
  pause
  exit /b 1
)
if not exist "frontend\dist\index.html" (
  echo [PulseRadar] 前端尚未构建，正在构建……
  call npm --prefix frontend run build
  if errorlevel 1 (
    echo [PulseRadar] 前端构建失败。
    pause
    exit /b 1
  )
)

echo [PulseRadar] 正在后台启动服务……
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run-background.ps1"
if errorlevel 1 (
  echo [PulseRadar] 启动失败，请查看 logs\server.stderr.log
  pause
  exit /b 1
)

rem Wait up to 30 seconds for the health check (first start may run migrations and a backup).
for /l %%i in (1,1,30) do (
  curl.exe -sf -o nul -m 2 "%URL%/api/health" && goto open
  ping -n 2 127.0.0.1 >nul
)
echo [PulseRadar] 30 秒内服务未就绪，请查看 logs\server.stderr.log
pause
exit /b 1

:open
echo [PulseRadar] 服务已在后台运行：%URL%
start "" "%URL%"
exit /b 0
