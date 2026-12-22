# Persian ALPR launcher for Windows (PowerShell)
#
#   .\run.ps1                    # CPU, http://localhost:8088
#   .\run.ps1 -Gpu               # attach the GPU (needs onnxruntime-gpu, see docs/WINDOWS.md)
#   .\run.ps1 -Provider cuda     # force CUDA instead of TensorRT
#   .\run.ps1 -Provider openvino # Intel CPU/iGPU/NPU speed-up (needs onnxruntime-openvino)
#   .\run.ps1 -Port 9000 -Dev    # other port, vite dev server on :5173
#
# If PowerShell blocks the script once, allow it for this session:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# NOTE: this script downloads the ONNX weights on first start. For a machine
# without internet use RUN.bat (graphical launcher, installs from .\wheels).

param(
    [switch]$Gpu,
    [ValidateSet("auto", "tensorrt", "cuda", "openvino", "cpu", "")]
    [string]$Provider = "",
    [int]$Port = 8088,
    [switch]$Dev
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

$py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }
Write-Host "==> python: $py" -ForegroundColor Cyan
& $py -c "import sys; print(sys.version.split()[0])"

Write-Host "==> checking packages" -ForegroundColor Cyan
& $py -c "import fastapi, uvicorn, onnxruntime" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "    installing requirements…" -ForegroundColor Yellow
    & $py -m pip install -r requirements.txt
}

if ($Gpu) {
    Write-Host "==> GPU check" -ForegroundColor Cyan
    & $py scripts/check_gpu.py
    if (-not $Provider) { $Provider = "auto" }
}

if ($Provider) {
    $env:ALPR_PROVIDER = $Provider
    Write-Host "==> ALPR_PROVIDER=$Provider" -ForegroundColor Green
}

if ($env:ALPR_PROVIDER -in @("openvino", "ov", "intel")) {
    & $py -c "import onnxruntime as o; raise SystemExit(0 if 'OpenVINOExecutionProvider' in o.get_available_providers() else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) {
        $pyver = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
        if ([version]$pyver -ge [version]"3.14") {
            Write-Host "    ALPR_PROVIDER=openvino needs the OpenVINO EP, and Intel publishes no" -ForegroundColor Yellow
            Write-Host "    wheel for Python $pyver (the EP stops at 3.13)." -ForegroundColor Yellow
            Write-Host "    Run 3.13 for the ~2x speed-up, or drop -Provider and use the CPU EP." -ForegroundColor Yellow
        } else {
            Write-Host "    the OpenVINO EP is missing - install it with:" -ForegroundColor Yellow
            Write-Host "      pip uninstall -y onnxruntime; pip install -r requirements-openvino.txt" -ForegroundColor Yellow
        }
    }
}

Write-Host "==> fetching models" -ForegroundColor Cyan
$ZipFlag = @()
if ($env:ALPR_FETCH_ZIP -eq "1") { $ZipFlag = @("--with-zip") }
if ($env:ALPR_FETCH_HEZAR -eq "1") {
    & $py scripts/fetch_models.py --with-hezar @ZipFlag
} else {
    & $py scripts/fetch_models.py @ZipFlag
}

if ($Dev) {
    Write-Host "==> dev mode: vite :5173 + api :$Port" -ForegroundColor Cyan
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c cd frontend && npm install && npm run dev"
    & $py -m uvicorn backend.main:app --host 0.0.0.0 --port $Port --reload --timeout-graceful-shutdown 3
    exit
}

if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Host "==> building dashboard" -ForegroundColor Cyan
    Push-Location frontend
    npm install --no-audit --no-fund
    npm run build
    Pop-Location
}

Write-Host ""
Write-Host "==> serving on http://localhost:$Port  (dashboard at /)" -ForegroundColor Green
Write-Host "    provider = $(if ($env:ALPR_PROVIDER) { $env:ALPR_PROVIDER } else { 'auto (cpu here)' })"
Write-Host "    check   -> http://localhost:$Port/api/health  (look at compute.sessions)"
Write-Host ""
& $py -m uvicorn backend.main:app --host 0.0.0.0 --port $Port --timeout-graceful-shutdown 3
