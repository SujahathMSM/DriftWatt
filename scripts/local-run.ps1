# Run in its own PowerShell process. The password is sealed by Windows DPAPI for this user.
param([string]$Bin = 'C:\Program Files\PostgreSQL\18\bin')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$root = (New-Item -ItemType Directory -Path .runtime -Force).FullName
$dir = Join-Path $root 'postgres'
$sealed = Join-Path $root 'local.credential'
$py = (Resolve-Path -LiteralPath '.\ops\.venv\Scripts\python.exe').Path
if (Test-Path -LiteralPath "$root\stop") {throw 'Stop marker present'}
if (Test-Path -LiteralPath "$root\supervisor.pid") {
    $ownerId = [int](Get-Content -LiteralPath "$root\supervisor.pid")
    if (Get-Process -Id $ownerId -ErrorAction SilentlyContinue) {throw 'Supervisor already active'}
}
$PID | Set-Content -LiteralPath "$root\supervisor.pid"
$started = $false
try {
    if (-not (Test-Path -LiteralPath $sealed)) {
        $secret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        ConvertTo-SecureString $secret -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -LiteralPath $sealed
    }
    $secure = Get-Content -LiteralPath $sealed | ConvertTo-SecureString
    $secret = [Net.NetworkCredential]::new('', $secure).Password
    if (-not (Test-Path -LiteralPath "$dir\PG_VERSION")) {
        $pw = Join-Path $env:TEMP ('dw-' + [guid]::NewGuid().ToString('N'))
        try {
            [IO.File]::WriteAllText($pw,$secret.Substring(64))
            & "$Bin\initdb.exe" -D $dir -A scram-sha-256 --pwfile=$pw -U dw_owner -E UTF8 --locale=C
            if ($LASTEXITCODE) {throw 'initdb failed'}
        } finally { if(Test-Path -LiteralPath $pw) {Remove-Item -LiteralPath $pw -Force} }
    }
    & "$Bin\pg_ctl.exe" -D $dir -l "$root\pg.log" -o "-p 18543 -h 127.0.0.1" -w start
    if ($LASTEXITCODE) {throw 'Database startup failed'}
    $started = $true
    $env:PGHOST='127.0.0.1'
    $env:PGPORT='18543'
    $env:PGUSER='dw_owner'
    $env:PGDATABASE='postgres'
    $env:PGPASSWORD=$secret.Substring(64)
    $env:DW_DUMP="$Bin\pg_dump.exe"
    $env:DW_RESTORE="$Bin\pg_restore.exe"
    $env:DRIFTWATT_COMMIT=git rev-parse HEAD
    $env:DRIFTWATT_DSN="host=127.0.0.1 port=18543 dbname=postgres user=dw_writer password=$($secret.Substring(0,32))"
    $env:DW_READ_DSN="host=127.0.0.1 port=18543 dbname=postgres user=dw_reader password=$($secret.Substring(32,32))"
    $env:MLFLOW_DISABLE_AGENT_HINT='1'
    & $py -m driftwatt.operations.local_init
    if ($LASTEXITCODE) {throw 'Initialization failed'}
    & $py -m driftwatt.operations.supervisor
    if ($LASTEXITCODE) {throw 'Supervisor failed'}
} finally {
    if ($started) { & "$Bin\pg_ctl.exe" -D $dir -m fast -w stop }
    Remove-Item -LiteralPath "$root\supervisor.pid" -ErrorAction SilentlyContinue
}
