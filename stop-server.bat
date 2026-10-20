@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem Stops only the processes start-server.bat recorded (PID, start time and command line checked) and their children.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0.project-launcher\server.ps1" -Action Stop
if errorlevel 1 (
  echo.
  echo [PulseRadar] 停止失败，原因见上方。
  if /i not "%PROJECT_LAUNCHER_NONINTERACTIVE%"=="1" pause
  exit /b 1
)
exit /b 0
