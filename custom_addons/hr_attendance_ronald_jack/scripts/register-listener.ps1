# Optional. Run under the same Windows identity and user environment as Odoo.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Database)
$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot 'listen.cmd'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = "Odoo-D2000-$Database"
if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
    throw "Task already exists. Review it in Task Scheduler."
}
foreach ($key in 'D2000_HOST','D2000_MAC','D2000_COMM_KEY') {
    if (-not [Environment]::GetEnvironmentVariable($key, 'User')) {
        throw "Missing user variable $key"
    }
}
$action = New-ScheduledTaskAction -Execute $env:ComSpec -Argument ('/d /s /c ""{0}" {1}"' -f $runner,$Database)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings
