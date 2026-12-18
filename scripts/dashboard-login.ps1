# Use in a private PowerShell 7 window on the trial host. Do not redirect this output.
$ErrorActionPreference = 'Stop'
$sealed = Join-Path $PSScriptRoot '..\.runtime\local.credential'
$secure = Get-Content -LiteralPath $sealed | ConvertTo-SecureString
$key = [Net.NetworkCredential]::new('', $secure).Password.Substring(64)
$hmac = [System.Security.Cryptography.HMACSHA256]::new([Text.Encoding]::UTF8.GetBytes($key))
try {
    $bytes = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes('driftwatt-grafana'))
    [Convert]::ToHexString($bytes).ToLowerInvariant()
} finally { $hmac.Dispose() }
