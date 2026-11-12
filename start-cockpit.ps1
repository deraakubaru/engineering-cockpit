# Engineering Cockpit v0.1 — Local Dev Launcher (ADR-055)
Write-Host "Starting Engineering Cockpit v0.1..." -ForegroundColor Cyan

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$BackendDir'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$FrontendDir'; npm run dev"

Write-Host "Backend API running on:  http://127.0.0.1:8765 (Docs: http://127.0.0.1:8765/docs)" -ForegroundColor Green
Write-Host "Frontend UI running on:  http://127.0.0.1:5175" -ForegroundColor Green

