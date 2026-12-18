$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "data\deshpriya_crm.db")) {
    Write-Host "Running initial 7-source ETL..."
    python -m backend.etl
}

if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Host "Building React frontend..."
    Push-Location frontend
    npm install
    npm run build
    Pop-Location
}

Write-Host "Starting Deshpriya 6080 CRM on http://localhost:8000 (LAN: 0.0.0.0:8000)"
python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
