# Build the Windows .exe folder (and optional .zip) for img2pxl.
#
# Prereq: `uv sync --extra packaging` (the `packaging` extra pulls in
# PyInstaller; `uv sync` alone — or even `uv sync --extra dev` — skips it).
#
# Optional env vars:
#   IMG2PXL_SKIP_ZIP=1   Skip the post-build Compress-Archive step.

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = Split-Path -Parent $ScriptDir
Set-Location $RepoRoot

# ---- Sanity check: PyInstaller must be importable inside the uv env ----
& uv run python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Error @"
PyInstaller is not installed in the uv environment.

Run this first, then re-invoke the build script:

    uv sync --extra packaging

(uv sync and uv sync --extra dev both skip the 'packaging' extra by design.)
"@
    exit 1
}

# ---- Read version from the package's single source of truth ----
$version = & uv run python -c "from img2pxl import __version__; print(__version__)"
Write-Host "==> Building img2pxl $version for Windows"

# ---- Clean previous output ----
if (Test-Path build)        { Remove-Item -Recurse -Force build }
if (Test-Path dist\img2pxl) { Remove-Item -Recurse -Force dist\img2pxl }

# ---- Freeze ----
& uv run pyinstaller --noconfirm packaging\img2pxl.spec
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller failed (exit $LASTEXITCODE)"
    exit $LASTEXITCODE
}

if (-not (Test-Path "dist\img2pxl\img2pxl.exe")) {
    Write-Error "PyInstaller did not produce dist\img2pxl\img2pxl.exe"
    exit 1
}

# ---- Optional zip step (skipped if IMG2PXL_SKIP_ZIP=1) ----
if (-not $env:IMG2PXL_SKIP_ZIP) {
    $zipPath = "dist\img2pxl-$version-windows.zip"
    if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
    Write-Host "==> Compressing to $zipPath"
    Compress-Archive -Path dist\img2pxl\* -DestinationPath $zipPath -Force
}

Write-Host ""
Write-Host "==> Done."
Write-Host "    Folder: dist\img2pxl\"
Write-Host "    Launch: dist\img2pxl\img2pxl.exe"
if (-not $env:IMG2PXL_SKIP_ZIP) {
    Write-Host "    Zip:    dist\img2pxl-$version-windows.zip"
}
Write-Host ""
Write-Host "Notes for unsigned distribution"
Write-Host "-------------------------------"
Write-Host "* First launch will trigger SmartScreen ('Windows protected your"
Write-Host "  PC'); click 'More info' -> 'Run anyway'. This is expected for"
Write-Host "  unsigned executables."
Write-Host "* For Authenticode-signed builds see ARCHITECTURE.md."
