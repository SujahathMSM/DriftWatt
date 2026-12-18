param([ValidateSet('status','rollback')][string]$Action='status')
$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$old = $env:DRIFTWATT_DSN
try {
    $secure = Get-Content -LiteralPath .runtime/local.credential | ConvertTo-SecureString
    $secret = [Net.NetworkCredential]::new('', $secure).Password
    $base = 'host=127.0.0.1 port=18543 dbname=postgres'
    if ($Action -eq 'rollback') {
        $env:DRIFTWATT_DSN="$base user=dw_writer password=$($secret.Substring(0,32))"
        & .\ops\.venv\Scripts\python.exe -m driftwatt.operations.jobs rollback
    } else {
        $env:DRIFTWATT_DSN="$base user=dw_reader password=$($secret.Substring(32,32))"
        & .\ops\.venv\Scripts\python.exe -m driftwatt.operations.status
    }
    if ($LASTEXITCODE) {throw "Trial $Action failed"}
} finally { $env:DRIFTWATT_DSN=$old }
