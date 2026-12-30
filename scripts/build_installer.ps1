# Compile the Windows installer (Inno Setup) from dist\SkyslampWhisper.
#
# Prerequisites: build the app first (build.ps1, preferably with -BundleDefaultModel
# so the installer ships GigaAM v4 for offline use) and install Inno Setup 6.3+ or 7.x.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
#   powershell -ExecutionPolicy Bypass -File build.ps1 -BundleDefaultModel -Zip -Installer
#
# Output: dist\SkyslampWhisper-<version>-win-x64-setup.exe
param(
    [string]$Python = "",
    [string]$Version = ""
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Python) {
    $candidates = @((Join-Path $root ".venv\Scripts\python.exe"), (Join-Path $root "venv\Scripts\python.exe"))
    $Python = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Python) { $Python = "python" }
}
$pyCmd = Get-Command $Python -ErrorAction SilentlyContinue
if (-not $pyCmd) { throw "Python not found: $Python. Pass -Python <path-to-python.exe>." }
$Python = $pyCmd.Source

if (-not $Version) {
    $Version = (& $Python -c "import sys; sys.path.insert(0, 'src'); from utils import APP_VERSION; print(APP_VERSION)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Version) { throw "Could not read APP_VERSION" }
}

$appDir = Join-Path $root "dist\SkyslampWhisper"
if (-not (Test-Path (Join-Path $appDir "SkyslampWhisper.exe"))) {
    throw "dist\SkyslampWhisper\SkyslampWhisper.exe not found. Run build.ps1 first."
}
if (-not (Test-Path (Join-Path $appDir "src\config.yaml"))) {
    throw "dist\SkyslampWhisper\src\config.yaml is missing - the package is incomplete."
}

# Inno Setup compiler: Inno Setup 7 or 6, machine-wide or per-user.
$pf86 = ${env:ProgramFiles(x86)}
$isccCandidates = @(
    (Join-Path $pf86 "Inno Setup 7\ISCC.exe"),
    (Join-Path $pf86 "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 7\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) {
    throw "ISCC.exe (Inno Setup 6.3+ or 7.x) not found. Install Inno Setup and re-run."
}
Write-Host "== Inno Setup: $iscc ==" -ForegroundColor Cyan

$iss = Join-Path $root "installer\SkyslampWhisper.iss"
$setup = Join-Path $root "dist\SkyslampWhisper-$Version-win-x64-setup.exe"
Remove-Item -Force $setup -ErrorAction SilentlyContinue

& $iscc "/DAppVersion=$Version" $iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compile failed ($LASTEXITCODE)" }
if (-not (Test-Path $setup)) { throw "Installer was not produced: $setup" }

$size = [math]::Round((Get-Item $setup).Length / 1MB, 1)
Write-Host "SETUP: $setup ($size MB)" -ForegroundColor Green
exit 0
