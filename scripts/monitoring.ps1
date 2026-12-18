# Optional workspace-local binaries for the trial. No services or PATH changes.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Path .runtime -Force | Out-Null
function Get-VerifiedRelease([string]$Url, [string]$Path, [string]$Expected) {
    if (-not (Test-Path -LiteralPath $Path)) {
        Invoke-WebRequest -Uri $Url -OutFile $Path -TimeoutSec 600
    }
    if ((Get-FileHash -LiteralPath $Path).Hash -ne $Expected) {
        throw "Unexpected download checksum for $Path"
    }
}
Get-VerifiedRelease 'https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.windows-amd64.zip' '.runtime/prometheus.zip' '855e5b8faef5b332da9ee49dd18cb14eaa8e215cdccf0a7e54c3f24cec39f3d9'
if (-not (Test-Path .runtime/prometheus-3.17.0.windows-amd64/prometheus.exe)) {
    Expand-Archive -LiteralPath .runtime/prometheus.zip -DestinationPath .runtime
}
Get-VerifiedRelease 'https://dl.grafana.com/grafana/release/13.4.0/grafana_13.4.0_47910217634_windows_amd64.tar.gz' '.runtime/grafana.tar.gz' 'f08399b77b1725de5bdd127d819c642ce8c90bd00ace72f7a7215916ce610029'
if (-not (Test-Path .runtime/grafana/bin/grafana.exe)) {
    New-Item -ItemType Directory -Path .runtime/grafana -Force | Out-Null
    tar.exe -xzf .runtime/grafana.tar.gz -C .runtime/grafana --strip-components 1
    if ($LASTEXITCODE) { throw 'Grafana extraction failed' }
}
& .runtime/prometheus-3.17.0.windows-amd64/promtool.exe test rules deployment/k3s/alert-tests.yml
if ($LASTEXITCODE) { throw 'Alert rule tests failed' }
