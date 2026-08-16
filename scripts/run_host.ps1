$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root
$env:PYTHONPATH = Join-Path $Root "src"
if (-not $env:KAFKA_BOOTSTRAP) { $env:KAFKA_BOOTSTRAP = "localhost:19092" }
if (-not $env:REDIS_URL) { $env:REDIS_URL = "redis://localhost:6379/0" }
if (-not $env:PG_DSN) { $env:PG_DSN = "postgresql://seal:seal@localhost:5432/seal" }
if (-not $env:KAFKA_PRODUCE) { $env:KAFKA_PRODUCE = "1" }

Write-Host "Checking infra..."
python tools/check_infra.py
if ($LASTEXITCODE -ne 0) {
  Write-Host "Infra not healthy — running make up..."
  docker compose up -d redpanda redpanda-console redis timescaledb emqx topic-init rp-connect
  Start-Sleep -Seconds 8
  python tools/check_infra.py
}

function Start-Seal([string]$Title, [string]$Module) {
  Start-Process -FilePath "python" -ArgumentList "-m", $Module -WorkingDirectory $Root `
    -WindowStyle Normal
  Write-Host "started $Module"
}

Start-Seal "ingestion" "ingestion"
Start-Seal "stream.worker" "stream.worker"
Start-Seal "ai.detector_service" "ai.detector_service"
Start-Seal "sink" "sink"
Start-Seal "agent.mesh" "agent.mesh"
Start-Seal "api.main" "api.main"

Write-Host ""
Write-Host "API  http://127.0.0.1:8000/health"
Write-Host "UI   cd web; npm run dev  -> http://localhost:5173"
Write-Host "Doctor: python tools/check_infra.py"
