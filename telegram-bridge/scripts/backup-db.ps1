<#
.SYNOPSIS
  Consistent SQLite backup of bridge.db (uses SQLite's online backup API, safe with WAL),
  then prunes old backups and rotated logs.
  NOTE: backups contain the original URLs and messages posted in Telegram. Keep them local.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\backup-db.ps1 -DryRun
#>
param(
    [int]$KeepBackups = 14,
    [int]$KeepLogDays = 30,
    [switch]$DryRun,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = (Get-Command python).Source }
$cfg = Get-Content (Join-Path $Root "config.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$db = $cfg.db_path
if (-not [System.IO.Path]::IsPathRooted($db)) { $db = Join-Path $Root $db }
$dir = Join-Path $Root "backups"
$dest = Join-Path $dir ("bridge-{0}.db" -f (Get-Date -Format "yyyyMMdd-HHmmss"))

if (-not (Test-Path $db)) {
    Write-Output "no database at $db; nothing to back up"
} elseif ($DryRun) {
    Write-Output "[DRY-RUN] would back up $db -> $dest"
} else {
    New-Item -ItemType Directory -Force $dir | Out-Null
    & $Python -I -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $db $dest
    if ($LASTEXITCODE -ne 0) { throw "backup failed" }
    Write-Output "backed up -> $dest"
}

if (Test-Path $dir) {
    $old = Get-ChildItem $dir -Filter "bridge-*.db" | Sort-Object Name -Descending | Select-Object -Skip $KeepBackups
    foreach ($f in $old) {
        if ($DryRun) { Write-Output "[DRY-RUN] would delete old backup $($f.Name)" } else { Remove-Item $f.FullName -Confirm:$false }
    }
}
& (Join-Path $PSScriptRoot "rotate-logs.ps1") -KeepDays $KeepLogDays -DryRun:$DryRun
