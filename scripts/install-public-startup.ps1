param([switch]$UpdateAction)
$ErrorActionPreference = 'Stop'
$name = 'PulseRadar-Public'
$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $PSScriptRoot 'launch-public-supervisor.py'
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Project pythonw.exe was not found.' }
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $launcher + '"') -WorkingDirectory $root
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and $UpdateAction) {
    $legacyScript = Join-Path $PSScriptRoot 'public-supervisor.ps1'
    if ($existing.Actions.Count -ne 1 -or $existing.Actions[0].WorkingDirectory -ne $root -or
        ($existing.Actions[0].Arguments -notlike ('*"' + $legacyScript + '"') -and
         $existing.Actions[0].Arguments -ne ('"' + $launcher + '"'))) {
        throw 'The existing task does not belong to this project.'
    }
    Set-ScheduledTask -TaskName $name -Action $action | Select-Object TaskName, State
    exit 0
}
if ($existing) {
    throw 'PulseRadar-Public already exists; refusing to overwrite.'
}
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'PulseRadar public read-only gateway and tunnel supervisor; independent of editor apps.' | Select-Object TaskName, State
