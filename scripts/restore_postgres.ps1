[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$DatabaseBackup,
    [Parameter(Mandatory=$true)][string]$MediaBackup
)
$ErrorActionPreference = "Stop"
py -3.12 (Join-Path $PSScriptRoot "postgres_recovery.py") restore $DatabaseBackup $MediaBackup
if ($LASTEXITCODE -ne 0) { throw "BizSuite restore failed." }
