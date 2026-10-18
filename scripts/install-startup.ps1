$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'run-background.ps1'
$taskName = 'PulseRadar-Local'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw '已存在 PulseRadar-Local 任务；请先核对现有配置，脚本不会覆盖。'
}
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $script + '"')
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description '仅在当前用户登录时启动本机 PulseRadar。具体采集时间由应用调度器维护。' | Select-Object TaskName,State
