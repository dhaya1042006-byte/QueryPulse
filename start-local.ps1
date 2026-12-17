$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting PGlite (127.0.0.1:5435), FastAPI (127.0.0.1:8000), and Next.js (localhost:3000)..."

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\pglite-db'; node server.mjs"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\backend'; .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\frontend'; npm.cmd run dev"

Write-Host "Open http://localhost:3000 in your browser."
