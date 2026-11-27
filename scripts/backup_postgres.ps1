[CmdletBinding()]
param([string]$BackupDirectory = "backups")
$ErrorActionPreference = "Stop"
py -3.12 (Join-Path $PSScriptRoot "postgres_recovery.py") backup $BackupDirectory
if ($LASTEXITCODE -ne 0) { throw "BizSuite backup failed." }
