$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $repoRoot "backend"
$frontendDir = Join-Path $repoRoot "frontend"
$venvPython = Join-Path $backendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    throw "Backend virtualenv not found at $venvPython. Run setup first."
}

Write-Host "Starting AShare Copilot Backend on http://127.0.0.1:8000 ..."
$backendProc = Start-Process -FilePath $venvPython -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $backendDir -PassThru

Write-Host "Starting AShare Copilot Frontend on http://127.0.0.1:5173 ..."
$frontendProc = Start-Process -FilePath "node.exe" -ArgumentList "./node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "5173" -WorkingDirectory $frontendDir -PassThru

Write-Host "AShare Copilot is running. Open http://127.0.0.1:5173 in your browser."
Write-Host "Press Enter to stop both servers..."
Read-Host | Out-Null

Stop-Process -Id $backendProc.Id -ErrorAction SilentlyContinue
Stop-Process -Id $frontendProc.Id -ErrorAction SilentlyContinue
