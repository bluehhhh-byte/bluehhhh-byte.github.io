<#
.SYNOPSIS
  Prepare Windows Task Scheduler tasks for telegram-bridge. DRY RUN BY DEFAULT.
.DESCRIPTION
  Without -Apply nothing is registered: the script only prints what it would register.
  Register only after the owner has approved, with -Apply.
    TelegramBridge          daemon, at logon, restarts on failure
    TelegramBridge-Nightly  classify + Obsidian export, daily 03:05 (code refuses outside 03:00-05:00)
    TelegramBridge-Backup   DB backup + log cleanup, daily 05:30
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install-tasks.ps1 -DryRun
  powershell -ExecutionPolicy Bypass -File scripts\install-tasks.ps1 -Apply      # owner-approved only
#>
param(
    [ValidateSet("All", "Bridge", "Nightly", "Backup")] [string]$Task = "All",
    [switch]$Apply,
    [switch]$DryRun,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Config = Join-Path $Root "config.json"
if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $cmd) { throw "python not found; pass -Python <path>" }
    $Python = $cmd.Source
}
if (-not (Test-Path $Config)) { throw "config.json not found at $Config" }
$doApply = $Apply -and -not $DryRun

$defs = @(
    @{ Name = "TelegramBridge"; Args = "-m tgbridge --config `"$Config`""; Trigger = "logon"; Limit = [TimeSpan]::Zero },
    @{ Name = "TelegramBridge-Nightly"; Args = "-m tgbridge.nightly --config `"$Config`""; Trigger = "03:05"; Limit = New-TimeSpan -Minutes 110 },
    @{ Name = "TelegramBridge-Backup"; Args = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSScriptRoot\backup-db.ps1`""; Trigger = "05:30"; Limit = New-TimeSpan -Minutes 30; Exe = "powershell.exe" }
)
$want = @{ All = $defs; Bridge = @($defs[0]); Nightly = @($defs[1]); Backup = @($defs[2]) }[$Task]

foreach ($d in $want) {
    $exe = if ($d.Exe) { $d.Exe } else { $Python }
    $action = New-ScheduledTaskAction -Execute $exe -Argument $d.Args -WorkingDirectory $Root
    if ($d.Trigger -eq "logon") {
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    } else {
        $trigger = New-ScheduledTaskTrigger -Daily -At $d.Trigger
    }
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable:$false -MultipleInstances IgnoreNew `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit $d.Limit `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    $existing = Get-ScheduledTask -TaskName $d.Name -ErrorAction SilentlyContinue
    $state = if ($existing) { "exists (would be replaced)" } else { "not registered" }
    Write-Output ("[{0}] {1}: {2} {3} | trigger={4} | limit={5} | cwd={6} | {7}" -f `
        $(if ($doApply) { "APPLY" } else { "DRY-RUN" }), $d.Name, $exe, $d.Args, $d.Trigger, $d.Limit, $Root, $state)
    if ($doApply) {
        Register-ScheduledTask -TaskName $d.Name -Action $action -Trigger $trigger -Settings $settings `
            -Principal $principal -Description "telegram-bridge ($($d.Name))" -Force | Out-Null
        Write-Output "  registered $($d.Name)"
    }
}
if (-not $doApply) { Write-Output "Dry run only. Nothing was registered. Use -Apply after the owner approves." }
