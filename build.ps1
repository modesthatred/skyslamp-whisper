# Build Skyslamp Whisper for Windows (PyInstaller onedir).
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File build.ps1
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Python .venv\Scripts\python.exe
#   powershell -ExecutionPolicy Bypass -File build.ps1 -BundleDefaultModel -Zip -Installer
#
# Output: dist\SkyslampWhisper\SkyslampWhisper.exe (+ optional .zip and Inno Setup installer).
# Local models are NOT bundled by default: the app downloads the chosen model on
# first use. Pass -BundleDefaultModel to include GigaAM v4 (255 MB) for offline use.
# Pass -Installer to compile dist\SkyslampWhisper-<version>-win-x64-setup.exe with
# Inno Setup (requires ISCC.exe 6.3+ or 7.x; see scripts\build_installer.ps1).
param(
    [string]$Python = "",
    [switch]$BundleDefaultModel,
    [switch]$Zip,
    [switch]$Installer
)

# Native tools (transcribe.cpp, PyInstaller) log to stderr; with ErrorActionPreference=Stop
# Windows PowerShell 5.1 turns that into a terminating NativeCommandError, so we keep
# Continue here and check $LASTEXITCODE explicitly after every native step.
$ErrorActionPreference = "Continue"
$src = $PSScriptRoot
Set-Location $src

if (-not $Python) {
    $candidates = @((Join-Path $src ".venv\Scripts\python.exe"), (Join-Path $src "venv\Scripts\python.exe"))
    $Python = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Python) { $Python = "python" }
}
$pyCmd = Get-Command $Python -ErrorAction SilentlyContinue
if (-not $pyCmd) { throw "Python not found: $Python. Pass -Python <path-to-python.exe>." }
$Python = $pyCmd.Source

$version = (& $Python -c "import sys; sys.path.insert(0, 'src'); from utils import APP_VERSION; print(APP_VERSION)").Trim()
if ($LASTEXITCODE -ne 0) { throw "Could not read APP_VERSION" }
Write-Host "== Skyslamp Whisper $version ==" -ForegroundColor Cyan

& $Python -c "import PyInstaller, transcribe_cpp, PySide6, sounddevice, soundfile, webrtcvad, httpx, yaml" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Build dependencies are missing. Run: `"$Python`" -m pip install -r requirements-dev.txt"
}

Write-Host "== Secret scan ==" -ForegroundColor Cyan
& $Python "scripts\check_secrets.py"
if ($LASTEXITCODE -ne 0) { throw "Secret scan failed - refusing to build." }

Write-Host "== Assets ==" -ForegroundColor Cyan
if (Test-Path "assets\icon-source.png") {
    & $Python "scripts\make_assets.py"
    if ($LASTEXITCODE -ne 0) { throw "Asset generation failed" }
}
foreach ($f in @("assets\app.ico", "assets\app-icon.png", "assets\splash.png")) {
    if (-not (Test-Path $f)) { throw "Missing required asset: $f" }
}

$scratch = Join-Path $src "_build"
$out = Join-Path $src "dist\SkyslampWhisper"
Remove-Item -Recurse -Force $scratch -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $out -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $scratch | Out-Null

# Broken webrtcvad hook in pyinstaller-hooks-contrib (if present) interferes with the build.
$site = & $Python -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
$badHook = Join-Path $site "_pyinstaller_hooks_contrib\stdhooks\hook-webrtcvad.py"
if (Test-Path $badHook) { Remove-Item -Force $badHook; Write-Host "Removed broken webrtcvad hook." }

Write-Host "== PyInstaller ==" -ForegroundColor Cyan
$verInfo = Join-Path $scratch "version_info.txt"
& $Python "scripts\make_version_info.py" $verInfo | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Version info generation failed" }
& $Python -m PyInstaller --noconfirm --clean --windowed --name SkyslampWhisper `
    --icon (Join-Path $src "assets\app.ico") `
    --version-file $verInfo `
    --splash (Join-Path $src "assets\splash.png") `
    --paths (Join-Path $src "src") `
    --collect-all transcribe_cpp --collect-all transcribe_cpp_native `
    --collect-all sounddevice --collect-all soundfile `
    --hidden-import webrtcvad --hidden-import _webrtcvad `
    --hidden-import PySide6.QtSvg --hidden-import winsound `
    --hidden-import httpx --hidden-import socksio --collect-submodules socksio `
    --hidden-import local_models --hidden-import transcription --hidden-import speech_api `
    --hidden-import flowlog --hidden-import usage --hidden-import history --hidden-import ui.help_window `
    --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuickWidgets `
    --exclude-module PySide6.QtWebEngine --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtWebChannel --exclude-module PySide6.QtWebSockets `
    --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets `
    --exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtNfc `
    --exclude-module PySide6.QtSensors --exclude-module PySide6.QtSerialPort --exclude-module PySide6.QtPositioning `
    --exclude-module PySide6.QtLocation --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest `
    --exclude-module PySide6.QtHelp --exclude-module PySide6.QtDesigner `
    --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.Qt3DCore `
    --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtPdf `
    --exclude-module PyQt5 --exclude-module matplotlib --exclude-module scipy --exclude-module pandas `
    --exclude-module PIL --exclude-module IPython --exclude-module pytest `
    --distpath (Join-Path $scratch "dist") --workpath (Join-Path $scratch "build") --specpath $scratch `
    (Join-Path $src "skyslamp_whisper.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }

$dd = Join-Path $scratch "dist\SkyslampWhisper"

# Trim Qt pieces the app never uses (keeps the release ~50-80 MB smaller).
$ps6 = Join-Path $dd "_internal\PySide6"
Remove-Item -Recurse -Force (Join-Path $ps6 "translations") -ErrorAction SilentlyContinue
foreach ($pg in 'sqldrivers','multimedia','position','sensors','webview','geoservices','3dinput','sceneparsers') {
    Remove-Item -Recurse -Force (Join-Path $ps6 "plugins\$pg") -ErrorAction SilentlyContinue
}

# Runtime assets only (exclude icon sources / masters / generators / docs).
New-Item -ItemType Directory -Force (Join-Path $dd "assets") | Out-Null
foreach ($asset in @("app-icon.png", "app.ico", "splash.png")) {
    if (-not (Test-Path (Join-Path $src "assets\$asset"))) { throw "Missing runtime asset: assets\$asset" }
    Copy-Item -Force (Join-Path $src "assets\$asset") (Join-Path $dd "assets\$asset")
}
New-Item -ItemType Directory -Force (Join-Path $dd "assets\sounds") | Out-Null
foreach ($wav in (Get-ChildItem (Join-Path $src "assets\sounds") -Filter "*.wav" -File)) {
    Copy-Item -Force $wav.FullName (Join-Path $dd "assets\sounds\$($wav.Name)")
}
New-Item -ItemType Directory -Force (Join-Path $dd "assets\help") | Out-Null
foreach ($img in (Get-ChildItem (Join-Path $src "assets\help") -Filter "*.png" -File)) {
    Copy-Item -Force $img.FullName (Join-Path $dd "assets\help\$($img.Name)")
}

# Fresh default config (never the developer's runtime src/config.yaml!).
New-Item -ItemType Directory -Force (Join-Path $dd "src") | Out-Null
Copy-Item -Force (Join-Path $src "src\config.example.yaml") (Join-Path $dd "src\config.yaml")
Copy-Item -Force (Join-Path $src "src\config_schema.yaml") (Join-Path $dd "src\config_schema.yaml")

foreach ($doc in @("README.md", "LICENSE", "CHANGELOG.md", "THIRD-PARTY-NOTICES.md", "API_KEY.example.txt")) {
    if (Test-Path (Join-Path $src $doc)) { Copy-Item -Force (Join-Path $src $doc) (Join-Path $dd $doc) }
}

# Make sure no real key file sneaks into the build.
foreach ($bad in @("API_KEY.txt", "КЛЮЧ_API.txt")) {
    if (Test-Path (Join-Path $dd $bad)) { Remove-Item -Force (Join-Path $dd $bad) }
}

if ($BundleDefaultModel) {
    Write-Host "== Bundling GigaAM v4 (offline package) ==" -ForegroundColor Cyan
    & $Python -c "import sys; sys.path.insert(0, 'src'); import local_models; print(local_models.download_model('gigaam_v4'))"
    if ($LASTEXITCODE -ne 0) { throw "Could not obtain the default model" }
    New-Item -ItemType Directory -Force (Join-Path $dd "models") | Out-Null
    Copy-Item -Force (Join-Path $src "models\gigaam-v4-e2e-rnnt-Q8_0.gguf") (Join-Path $dd "models\gigaam-v4-e2e-rnnt-Q8_0.gguf")
}

New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
Move-Item $dd $out

if ($Zip) {
    $suffix = if ($BundleDefaultModel) { "offline" } else { "online" }
    $zipPath = Join-Path $src "dist\SkyslampWhisper-$version-win-x64-$suffix.zip"
    Remove-Item -Force $zipPath -ErrorAction SilentlyContinue
    Compress-Archive -Path $out -DestinationPath $zipPath -CompressionLevel Optimal
    Write-Host "ZIP: $zipPath" -ForegroundColor Green
}

if ($Installer) {
    Write-Host "== Installer ==" -ForegroundColor Cyan
    & (Join-Path $src "scripts\build_installer.ps1") -Python $Python -Version $version
    if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
}

Remove-Item -Recurse -Force $scratch -ErrorAction SilentlyContinue
Write-Host "== BUILD DONE: $out ==" -ForegroundColor Green
exit 0
