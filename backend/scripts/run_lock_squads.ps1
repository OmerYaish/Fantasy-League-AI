<#
.SYNOPSIS
    One scheduled pass of the matchday squad lock job, for Windows Task Scheduler (or by hand).

.DESCRIPTION
    Runs `python -m app.cli lock-squads` with the backend's own virtual environment, retries it on failure,
    then runs `lock-squads --check`. The exit code is the check's result, so Task Scheduler's
    "Last Run Result" is 0 only when no matchday lock is overdue or incomplete.

    The job is idempotent: running it every few minutes is harmless, and nothing happens until a matchday's
    lock time has passed (by both this computer's clock and MongoDB's clock). Configuration, including the
    MongoDB connection string, is read by the backend from backend/.env; this script never reads or prints it.

    Output is appended to backend/logs/lock-squads.log (git-ignored), with no personal data or secrets.

.PARAMETER DryRun
    Report what would be captured without writing anything (safe at any time).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_lock_squads.ps1 -DryRun
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [int]$Attempts = 3,
    [int]$RetryDelaySeconds = 30
)

$ErrorActionPreference = "Stop"
$backend = Split-Path -Parent $PSScriptRoot
$python = Join-Path $backend ".venv\Scripts\python.exe"
$logDir = Join-Path $backend "logs"
$log = Join-Path $logDir "lock-squads.log"
$maxLogBytes = 1MB

if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
if ((Test-Path $log) -and (Get-Item $log).Length -gt $maxLogBytes) {
    Move-Item -Force $log "$log.1"  # keep one previous log
}

function Write-Log([string]$message) {
    $line = "{0} {1}" -f (Get-Date).ToString("yyyy-MM-ddTHH:mm:sszzz"), $message
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Host $line  # not Write-Output: functions below return only their exit code
}

function Invoke-Cli([string[]]$cliArgs) {
    # Runs the backend CLI from backend/ and logs its output; returns the exit code.
    Push-Location $backend
    $previous = $ErrorActionPreference
    # Windows PowerShell turns a native program's stderr into errors; "Stop" would abort on Python warnings.
    $ErrorActionPreference = "Continue"
    try {
        $env:PYTHONIOENCODING = "utf-8"
        $output = & $python -m app.cli @cliArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
        Pop-Location
    }
    foreach ($line in $output) { Write-Log ("  " + "$line") }
    return $code
}

if (-not (Test-Path $python)) {
    Write-Log "FAILED: backend virtual environment not found at .venv (see README, Developer Setup)."
    exit 2
}

$runArgs = @("lock-squads")
if ($DryRun) { $runArgs += "--dry-run" }

$code = 1
for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
    Write-Log ("lock-squads{0} attempt {1}/{2}" -f ($(if ($DryRun) { " --dry-run" } else { "" })), $attempt, $Attempts)
    $code = Invoke-Cli $runArgs
    if ($code -eq 0) { break }
    if ($attempt -lt $Attempts) { Start-Sleep -Seconds $RetryDelaySeconds }
}
if ($code -ne 0) { Write-Log "lock-squads FAILED after $Attempts attempts (exit $code); the next scheduled run retries." }

Write-Log "lock-squads --check"
$check = Invoke-Cli @("lock-squads", "--check")
if ($check -ne 0) { Write-Log "ALERT: the lock check failed, or a matchday lock is overdue or incomplete (exit $check)." }

# Non-zero when the lock run failed or a lock is overdue: visible as Task Scheduler's Last Run Result.
if ($code -ne 0) { exit $code }
exit $check
