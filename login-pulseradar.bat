@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title PulseRadar login
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\login.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
ping -n 6 127.0.0.1 >nul
