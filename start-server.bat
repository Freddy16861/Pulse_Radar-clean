@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title PulseRadar
rem Rebuild the frontend first when its sources changed since the last build.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\ensure-frontend.ps1"
if errorlevel 1 goto failed
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0.project-launcher\server.ps1" -Action Start
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo [PulseRadar] 启动失败，原因见上方；服务日志在 .local-server\backend.stderr.log
if /i not "%PROJECT_LAUNCHER_NONINTERACTIVE%"=="1" pause
exit /b 1
