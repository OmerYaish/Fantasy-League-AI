<#
.SYNOPSIS
    Registers (or removes) the Windows scheduled task that runs the matchday squad lock job every 5 minutes.

.DESCRIPTION
    Creates the task "FantasyLeague-LockSquads", which runs scripts/run_lock_squads.ps1:
    - every 5 minutes, indefinitely, so every future matchday lock is handled without changing dates;
    - as the current Windows user with logon type S4U: it runs whether or not that user is signed in to
      Windows, and no password is stored (registering S4U needs an elevated PowerShell);
    - StartWhenAvailable: a run missed while the computer was off or asleep starts as soon as it is back;
    - IgnoreNew: never two runs at once; 10-minute time limit; 3 automatic restarts a minute apart;
    - optional -WakeToRun to wake a sleeping computer (needs wake timers allowed in the power plan).

    The task holds only the script path: no connection strings, secrets or environment values. The backend
    reads its configuration from backend/.env at run time.

    Nothing is registered unless you run this script yourself.

.EXAMPLE
    # elevated PowerShell, from backend/
    .\scripts\register_lock_task.ps1             # register
    .\scripts\register_lock_task.ps1 -WakeToRun  # register, waking the computer for runs
    .\scripts\register_lock_task.ps1 -Unregister # remove
#>
[CmdletBinding()]
param(
    [switch]$WakeToRun,
    [switch]$Unregister,
    [string]$TaskName = "FantasyLeague-LockSquads",
    [int]$EveryMinutes = 5
)

$ErrorActionPreference = "Stop"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "Removed scheduled task $TaskName."
    return
}

$script = Join-Path $PSScriptRoot "run_lock_squads.ps1"
if (-not (Test-Path $script)) { throw "run_lock_squads.ps1 not found next to this script." }

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{0}"' -f $script) `
    -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
$principal = New-ScheduledTaskPrincipal -UserId ("{0}\{1}" -f $env:USERDOMAIN, $env:USERNAME) -LogonType S4U -RunLevel Limited
$settingsArgs = @{
    StartWhenAvailable         = $true
    MultipleInstances          = "IgnoreNew"
    ExecutionTimeLimit         = (New-TimeSpan -Minutes 10)
    RestartCount               = 3
    RestartInterval            = (New-TimeSpan -Minutes 1)
    AllowStartIfOnBatteries    = $true
    DontStopIfGoingOnBatteries = $true
    WakeToRun                  = [bool]$WakeToRun
}
$settings = New-ScheduledTaskSettingsSet @settingsArgs

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description "Fantasy League AI: capture saved squads when each matchday locks (idempotent; see README)." | Out-Null
Write-Output "Registered $TaskName (every $EveryMinutes minutes). Check: Get-ScheduledTaskInfo -TaskName $TaskName"
