# Run in a fresh PowerShell process from the repository root.
param([string]$Bin = 'C:\Program Files\PostgreSQL\18\bin', [switch]$Operations)
$ErrorActionPreference = 'Stop'
$env:PGDATA = $null
$tempRoot = (Resolve-Path -LiteralPath $env:TEMP).Path
$dir = Join-Path $tempRoot ('driftwatt-qa-' + [guid]::NewGuid().ToString('N'))
$pwfile = $dir + '.tmp'
$pass = [guid]::NewGuid().ToString('N')
# Let Windows choose an available loopback port outside the Hyper-V exclusions.
$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
try {
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
} finally { $listener.Stop() }
$started = $false
if (Test-Path -LiteralPath $dir) { throw 'Unexpected existing path' }
try {
    [IO.File]::WriteAllText($pwfile, $pass)
    & "$Bin\initdb.exe" -D $dir -A scram-sha-256 --pwfile=$pwfile -U driftwatt -E UTF8 --locale=C
    if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
    Remove-Item -LiteralPath $pwfile
    $env:DRIFTWATT_TEST_DSN = "host=127.0.0.1 port=$port user=driftwatt dbname=postgres password=$pass"
    $env:DRIFTWATT_DSN = $env:DRIFTWATT_TEST_DSN
    & "$Bin\pg_ctl.exe" -D $dir -l "$dir\postgres.log" -o "-p $port -h 127.0.0.1" -w start
    if ($LASTEXITCODE -ne 0) { throw "Database startup failed. Inspect $dir" }
    $started = $true
    if ($Operations) {
        $env:DRIFTWATT_COMMIT = git rev-parse HEAD
        $env:MLFLOW_DISABLE_AGENT_HINT = '1'
        $env:MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR = 'false'
        uv run --project ops --locked python -m pytest -q --tb=short tests ops/tests
    } else {
        uv run --locked pytest -q
    }
    if ($LASTEXITCODE -ne 0) { throw 'Test failure' }
    uv run --locked python -m driftwatt init-db
    if ($LASTEXITCODE -ne 0) { throw 'Schema initialization failed' }
    if (Test-Path -LiteralPath 'data/raw') {
        $sample = Get-ChildItem -LiteralPath 'data/raw' -Recurse -File -Filter '*.json' | Sort-Object FullName | Select-Object -First 1
        if ($sample) {
            foreach ($passNumber in 1,2) {
                uv run --locked python -m driftwatt replay $sample.FullName --postgres
                if ($LASTEXITCODE -ne 0) { throw "Replay failed on pass $passNumber" }
            }
        }
    }
}
finally {
    if (Test-Path -LiteralPath $pwfile) { Remove-Item -LiteralPath $pwfile -Force }
    if ($started) {
        & "$Bin\pg_ctl.exe" -D $dir -m fast -w stop
        if ($LASTEXITCODE -ne 0) { throw "Check temporary database at $dir" }
        $actual = (Resolve-Path -LiteralPath $dir).Path
        if ($actual -ne $dir -or (Split-Path $actual -Parent) -ne $tempRoot -or
            (Split-Path $actual -Leaf) -notmatch '^driftwatt-qa-[0-9a-f]{32}$') {
            throw 'Unexpected test directory'
        }
        Remove-Item -LiteralPath $actual -Recurse -Force
    }
}
