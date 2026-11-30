$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$taskNodePath = Join-Path $projectRoot '.tools\node-path.txt'
if (Test-Path -LiteralPath $taskNodePath) {
    $taskNodeFolder = (Get-Content -LiteralPath $taskNodePath -Raw).Trim()
    $env:Path = (Join-Path $projectRoot ('.tools\' + $taskNodeFolder)) + ';' + $env:Path
}
$env:npm_config_cache = Join-Path $projectRoot '.cache\npm'
$nodeMajor = [int]((& node --version) -replace '^v(\d+)\..*$', '$1')
if ($nodeMajor -lt 22) { throw 'La build richiede Node 22.12+ o 24 LTS. Il runtime del frontend non richiede Node.' }
Push-Location -LiteralPath (Join-Path $projectRoot 'frontend')
try {
    & npm.cmd ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & npm.cmd run build
    exit $LASTEXITCODE
} finally { Pop-Location }
