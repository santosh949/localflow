$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "1/2 Setting up Python AI sidecar (Python 3.12 + CUDA faster-whisper)..."
Set-Location "$Root\sidecar"
if (-not (Test-Path ".venv")) {
    uv venv --python 3.12 .venv
}
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

Write-Host "2/2 Installing frontend dependencies & building LocalFlow..."
Set-Location $Root
npm install
npm run tauri build -- --no-bundle

Write-Host "`nSetup complete! Run: .\src-tauri\target\release\localflow.exe"
