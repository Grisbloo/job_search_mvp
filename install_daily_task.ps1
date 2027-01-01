# Installs the hands-off daily job: runs 2 minutes after you log on
# (and daily at -Time as a fallback if the PC stays on), scans boards in
# parallel, auto-approves + submits top matches, and pops the HTML
# report open with a toast when done. Use -DryRun for approval mode.
#
# Usage (PowerShell, from the project folder):
#   .\install_daily_task.ps1            # daily at 08:00
#   .\install_daily_task.ps1 -Time 07:30
#   .\install_daily_task.ps1 -Uninstall
param(
    [string]$Time = "08:00",
    [int]$LogonDelayMinutes = 2,
    [switch]$DryRun,
    [switch]$Uninstall
)

$TaskName = "JobSearchMVP-Daily"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task $TaskName"
    exit 0
}

# Prefer a project venv, fall back to python on PATH.
$Python = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "python not found on PATH and no .venv in $ProjectDir" }
    $Python = $cmd.Source
}

$LogDir = Join-Path $ProjectDir "reports"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "daily-run.log"

$Mode = if ($DryRun) { "--popup" } else { "--auto --popup" }
$Action = New-ScheduledTaskAction -Execute $Python `
    -Argument "`"$ProjectDir\daily_run.py`" $Mode" -WorkingDirectory $ProjectDir
$LogonTrigger = New-ScheduledTaskTrigger -AtLogOn
$LogonTrigger.Delay = "PT${LogonDelayMinutes}M"
$DailyTrigger = New-ScheduledTaskTrigger -Daily -At $Time
$Trigger = @($LogonTrigger, $DailyTrigger)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)

# Register for the current user explicitly: without a principal, some
# machines throw 0x80070005 (access denied) for logon triggers.
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
    -LogonType Interactive -RunLevel Limited
try {
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
        -Settings $Settings -Principal $Principal -Force -ErrorAction Stop `
        -Description "Job Search MVP hands-off daily run (logon +2min, auto-submit, popup report)" | Out-Null
} catch {
    Write-Host "Register-ScheduledTask failed: $($_.Exception.Message)"
    Write-Host "Falling back to schtasks.exe..."
    $Cmd = "`"$Python`" `"$ProjectDir\daily_run.py`" $Mode"
    schtasks.exe /Create /TN $TaskName /TR $Cmd /SC ONLOGON /DELAY 0002:00 /F
    if ($LASTEXITCODE -ne 0) {
        Write-Host "schtasks also failed. Re-run this script in an"
        Write-Host "Administrator PowerShell (right-click > Run as administrator)."
        exit 1
    }
    Write-Host "Installed via schtasks (logon +2min only; no 08:00 fallback)."
    exit 0
}

Write-Host "Installed '$TaskName': at logon +$LogonDelayMinutes min and daily at $Time (mode: $Mode)"
Write-Host "  Python : $Python"
Write-Host "  Project: $ProjectDir"
Write-Host "  Reports: $LogDir\daily-YYYY-MM-DD.md"
Write-Host "Test it now with:  Start-ScheduledTask -TaskName $TaskName"
