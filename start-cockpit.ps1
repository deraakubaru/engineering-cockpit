# Engineering Cockpit v0.1 — Local Dev Launcher (ADR-055)
Write-Host "Starting Engineering Cockpit v0.1..." -ForegroundColor Cyan

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"

# Launch Backend in minimized PowerShell window with dedicated title
Start-Process powershell -WindowStyle Minimized -ArgumentList "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle = 'Engineering Cockpit - Backend (8765)'; cd '$BackendDir'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host localhost --port 8765 --reload"

# Launch Frontend in minimized PowerShell window with dedicated title
Start-Process powershell -WindowStyle Minimized -ArgumentList "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle = 'Engineering Cockpit - Frontend (5175)'; cd '$FrontendDir'; npm run dev"

Write-Host "Backend API running on:  http://localhost:8765 (Docs: http://localhost:8765/docs)" -ForegroundColor Green
Write-Host "Frontend UI running on:  http://localhost:5175" -ForegroundColor Green

# Wait briefly for dev servers to initialize, then launch default browser
Start-Sleep -Seconds 3
Start-Process "http://localhost:5175"
