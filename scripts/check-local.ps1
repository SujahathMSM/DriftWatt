# Restore only to a unique, temporary database on the local DriftWatt instance.
param([string]$Bin = 'C:\Program Files\PostgreSQL\18\bin')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$py = (Resolve-Path -LiteralPath 'ops\.venv\Scripts\python.exe').Path
$secure = Get-Content -LiteralPath .runtime/local.credential | ConvertTo-SecureString
$secret = [Net.NetworkCredential]::new('', $secure).Password
$env:PGHOST='127.0.0.1'
$env:PGPORT='18543'
$env:PGDATABASE='postgres'
$env:PGUSER='dw_owner'
$env:PGPASSWORD=$secret.Substring(64)
$env:DW_DUMP="$Bin\pg_dump.exe"
$env:DW_RESTORE="$Bin\pg_restore.exe"
$env:DRIFTWATT_DSN="host=127.0.0.1 port=18543 dbname=postgres user=dw_writer password=$($secret.Substring(0,32))"
$env:DW_READ_DSN="host=127.0.0.1 port=18543 dbname=postgres user=dw_reader password=$($secret.Substring(32,32))"
$env:DW_CREATEDB="$Bin\createdb.exe"
$env:DW_DROPDB="$Bin\dropdb.exe"
try {
    & $py scripts/check_local.py
    if ($LASTEXITCODE) { throw 'Local checks failed' }
} finally {
    Remove-Item Env:PGPASSWORD, Env:DW_READ_DSN, Env:DRIFTWATT_DSN
}
