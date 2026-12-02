$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Ensure Rust + WinLibs are on PATH
$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User") + ";$env:USERPROFILE\.cargo\bin"

# Clean up any stale LocalFlow / sidecar / Vite processes on 1420 or 8765
foreach ($port in @(1420, 8765)) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
    }
}
Get-Process localflow -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Host "Starting LocalFlow Python AI Sidecar (CUDA RTX 2050 + Groq)..."
$sidecarProc = Start-Process -FilePath "$Root\sidecar\.venv\Scripts\python.exe" `
    -ArgumentList "$Root\sidecar\server.py" `
    -WorkingDirectory "$Root\sidecar" `
    -WindowStyle Hidden `
    -PassThru

# Wait for sidecar /health before opening UI
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $null = Invoke-RestMethod "http://127.0.0.1:8765/health" -TimeoutSec 1
        $ready = $true
        break
    } catch {
        Start-Sleep -Milliseconds 300
    }
}
if (-not $ready) {
    Write-Warning "Sidecar did not respond on 8765 within 18s; continuing anyway..."
} else {
    Write-Host "Sidecar ready on 127.0.0.1:8765."
}

try {
    $releaseExe = "$Root\src-tauri\target\release\localflow.exe"
    if (Test-Path $releaseExe) {
        Write-Host "LocalFlow running (Release). Hold Right Alt anywhere to dictate!"
        & $releaseExe
    } else {
        Write-Host "Starting LocalFlow Tauri Dev (Hold Right Alt to dictate)..."
        Set-Location $Root
        npm run tauri dev
    }
}
finally {
    if ($sidecarProc -and !$sidecarProc.HasExited) {
        Stop-Process -Id $sidecarProc.Id -Force -ErrorAction SilentlyContinue
    }
}
