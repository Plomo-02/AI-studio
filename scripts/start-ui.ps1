param([switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$url = 'http://127.0.0.1:8000'

function Test-Studio {
    try {
        $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
        return $response.StatusCode -eq 200 -and $response.Content -match '<title>AI Studio'
    } catch { return $false }
}

if (-not (Test-Studio)) {
    if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Ambiente Python mancante: prepara .venv prima di avviare il laboratorio.' }
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'src\raglab\static\index.html'))) { throw 'Frontend da compilare: esegui scripts\build-ui.ps1.' }
    $logDirectory = Join-Path $projectRoot '.cache\ui-server'
    New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
    $runStamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $outputLog = Join-Path $logDirectory "$runStamp.out.log"
    $errorLog = Join-Path $logDirectory "$runStamp.err.log"
    $serverProcess = Start-Process -FilePath $pythonPath -ArgumentList '-u','-m','raglab','serve','--port','8000' -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if (Test-Studio) { break }
        if ($serverProcess.HasExited) { throw "Avvio non riuscito. Controlla il log: $errorLog" }
        Start-Sleep -Milliseconds 300
    }
    if (-not (Test-Studio)) { throw "Il server non risponde. Controlla il log: $errorLog" }
}

Write-Host "AI Studio pronto: $url"
Write-Host 'Il server continua in background anche chiudendo questa finestra.'
if (-not $NoBrowser) { Start-Process $url }
