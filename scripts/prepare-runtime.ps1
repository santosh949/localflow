param([switch]$WithCuda)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$runtime = Join-Path $PWD 'src-tauri/runtime'
if (Test-Path $runtime) { throw 'Use a clean build directory. Existing runtime will not be overwritten.' }
$python = uv python find --managed-python --no-project 3.12.13
if ($LASTEXITCODE) { throw 'Install managed CPython with uv python install 3.12.13 first.' }
$base = Split-Path $python
robocopy $base $runtime /E /XJ /R:1 /W:1 /XD site-packages __pycache__ /NFL /NDL /NJH /NJS
if ($LASTEXITCODE -ge 8) { throw 'Cannot stage Python' }
$packages = Join-Path $runtime 'Lib/site-packages'
$lock = Get-Content sidecar/windows.lock | Where-Object { $_ -notmatch '^nvidia-' }
$lock | uv pip install --only-binary :all: --link-mode copy --python "$runtime/python.exe" --target $packages -r -
if ($LASTEXITCODE) { throw 'Runtime dependency installation failed' }
& "$runtime/python.exe" -I -B -c "import faster_whisper, sherpa_onnx, uvicorn, fastapi, httpx, multipart, numpy, dotenv; print('Runtime imports passed')"
if ($LASTEXITCODE) { throw 'Packaged Python smoke test failed' }

if ($WithCuda) {
    $cuda = Join-Path $PWD 'src-tauri/cuda/runtime/Lib/site-packages'
    Get-Content sidecar/windows.lock | Where-Object { $_ -match '^nvidia-' } |
        uv pip install --only-binary :all: --link-mode copy --python "$runtime/python.exe" --target $cuda -r -
    if ($LASTEXITCODE) { throw 'CUDA runtime installation failed' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        "$PWD/src-tauri/cuda", "$PWD/src-tauri/LocalFlow-CUDA.zip",
        [System.IO.Compression.CompressionLevel]::Fastest, $false)
}
