<#
.SYNOPSIS
  Log rotation helper. The processes already rotate their own logs (5 MB x 5 via
  RotatingFileHandler). This script deletes rotated files (*.log.N) older than -KeepDays.
  It never touches the active *.log a process holds open.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\rotate-logs.ps1 -DryRun
#>
param([int]$KeepDays = 30, [switch]$DryRun)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$cut = (Get-Date).AddDays(-$KeepDays)
$old = Get-ChildItem $Root -File | Where-Object { $_.Name -match '\.log\.\d+$' -and $_.LastWriteTime -lt $cut }
if (-not $old) { Write-Output "no rotated logs older than $KeepDays days" }
foreach ($f in $old) {
    if ($DryRun) { Write-Output "[DRY-RUN] would delete $($f.Name)" } else { Remove-Item $f.FullName -Confirm:$false; Write-Output "deleted $($f.Name)" }
}
