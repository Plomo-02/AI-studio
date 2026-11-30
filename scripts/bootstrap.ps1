$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$env:UV_CACHE_DIR = Join-Path $projectRoot '.cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $projectRoot '.tools\python'
$taskTemp = Join-Path $projectRoot '.cache\tmp'
New-Item -ItemType Directory -Path $taskTemp -Force | Out-Null
$env:TMP = $taskTemp
$env:TEMP = $taskTemp
$uvPath = Join-Path $projectRoot '.tools\bin\uv.exe'
if (-not (Test-Path -LiteralPath $uvPath)) {
    python -m pip install --target .tools uv==0.13.6
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
& $uvPath sync --python 3.12 --managed-python --locked
exit $LASTEXITCODE
