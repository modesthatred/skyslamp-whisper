#!/usr/bin/env bash
# Build Skyslamp Whisper for Linux x86_64 (PyInstaller onedir) and optionally tar.gz.
#
# Run on Linux (e.g. Ubuntu 22.04+) from the repo root:
#   ./scripts/build_linux.sh                        # dist/SkyslampWhisper (online, no model)
#   ./scripts/build_linux.sh --tar                  # + ...-linux-x64-online.tar.gz
#   ./scripts/build_linux.sh --bundle-model --tar   # offline: GigaAM v4 bundled
#
# Requires: python3 with requirements-dev.txt, bash, tar; system libs libportaudio2
# (for running/smoke tests), libxcb-cursor0 etc. (see README -> Linux), and xvfb-run
# on headless machines (pynput imports the X server during PyInstaller analysis).
# Environment: PYTHON (default python3).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
BUNDLE_MODEL=0
TAR=0
for arg in "$@"; do
  case "$arg" in
    --bundle-model) BUNDLE_MODEL=1 ;;
    --tar) TAR=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

VERSION="$("$PYTHON" -c "import sys; sys.path.insert(0, 'src'); from utils import APP_VERSION; print(APP_VERSION)")"
echo "== Skyslamp Whisper $VERSION (Linux x86_64) =="

# pynput connects to the X server at import time, and PyInstaller imports it while
# collecting submodules. On a headless build host re-run under a virtual X server
# (xvfb-run) when one is available; explicit hidden imports below cover the case
# when it is not.
if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${_SKYSLAMP_XVFB:-}" ] \
   && command -v xvfb-run >/dev/null 2>&1; then
  export _SKYSLAMP_XVFB=1
  exec xvfb-run -a bash "$0" "$@"
fi

if ! "$PYTHON" -c "import PyInstaller, transcribe_cpp, PySide6, sounddevice, soundfile, webrtcvad, httpx, yaml" 2>/dev/null; then
  echo "Build dependencies are missing. Run: $PYTHON -m pip install -r requirements-dev.txt" >&2
  exit 1
fi

echo "== Secret scan =="
"$PYTHON" scripts/check_secrets.py

echo "== Assets =="
if [ -f assets/icon-source.png ]; then
  "$PYTHON" scripts/make_assets.py
fi
for f in assets/app.ico assets/app-icon.png assets/splash.png; do
  if [ ! -f "$f" ]; then echo "Missing required asset: $f" >&2; exit 1; fi
done

SCRATCH="$ROOT/_build"
OUT="$ROOT/dist/SkyslampWhisper"
rm -rf "$SCRATCH" "$OUT"
mkdir -p "$SCRATCH"

echo "== PyInstaller =="
"$PYTHON" -m PyInstaller --noconfirm --clean --name SkyslampWhisper \
  --paths "$ROOT/src" \
  --collect-all transcribe_cpp --collect-all transcribe_cpp_native \
  --collect-all sounddevice --collect-all soundfile \
  --collect-submodules pynput \
  --hidden-import pynput.keyboard._xorg --hidden-import pynput.mouse._xorg \
  --collect-submodules Xlib \
  --hidden-import evdev --collect-submodules evdev \
  --hidden-import webrtcvad --hidden-import _webrtcvad \
  --hidden-import PySide6.QtSvg \
  --hidden-import httpx --hidden-import socksio --collect-submodules socksio \
  --hidden-import local_models --hidden-import transcription --hidden-import speech_api \
  --hidden-import flowlog --hidden-import usage --hidden-import history --hidden-import ui.help_window \
  --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuickWidgets \
  --exclude-module PySide6.QtWebEngine --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets \
  --exclude-module PySide6.QtWebChannel --exclude-module PySide6.QtWebSockets \
  --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets \
  --exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtNfc \
  --exclude-module PySide6.QtSensors --exclude-module PySide6.QtSerialPort --exclude-module PySide6.QtPositioning \
  --exclude-module PySide6.QtLocation --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest \
  --exclude-module PySide6.QtHelp --exclude-module PySide6.QtDesigner \
  --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.Qt3DCore \
  --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtPdf \
  --exclude-module PyQt5 --exclude-module matplotlib --exclude-module scipy --exclude-module pandas \
  --exclude-module PIL --exclude-module IPython --exclude-module pytest \
  --distpath "$SCRATCH/dist" --workpath "$SCRATCH/build" --specpath "$SCRATCH" \
  "$ROOT/skyslamp_whisper.py"

DD="$SCRATCH/dist/SkyslampWhisper"

# Trim Qt pieces the app never uses (same idea as the Windows build; keeps the bundle smaller).
PS6="$DD/_internal/PySide6"
rm -rf "$PS6/translations" 2>/dev/null || true
for pg in sqldrivers multimedia position sensors webview geoservices 3dinput sceneparsers; do
  rm -rf "$PS6/plugins/$pg" 2>/dev/null || true
done

# Runtime assets (no icon sources / masters / generators / docs).
mkdir -p "$DD/assets/sounds" "$DD/assets/help" "$DD/src"
cp -f assets/app-icon.png assets/app.ico assets/splash.png "$DD/assets/"
cp -f assets/sounds/*.wav "$DD/assets/sounds/"
cp -f assets/help/*.png "$DD/assets/help/"

# Fresh default config (never the developer's runtime src/config.yaml), schema, docs.
cp -f src/config.example.yaml "$DD/src/config.yaml"
cp -f src/config_schema.yaml "$DD/src/config_schema.yaml"
for doc in README.md LICENSE CHANGELOG.md THIRD-PARTY-NOTICES.md API_KEY.example.txt; do
  cp -f "$doc" "$DD/"
done

# Linux per-user install / uninstall helpers shipped next to the executable.
cp -f packaging/linux/install.sh packaging/linux/uninstall.sh "$DD/"
chmod +x "$DD/install.sh" "$DD/uninstall.sh" "$DD/SkyslampWhisper"

# Make sure no real key file / user data sneaks into the build.
for bad in "API_KEY.txt" "history.jsonl"; do
  rm -f "$DD/$bad"
done

if [ "$BUNDLE_MODEL" = 1 ]; then
  echo "== Bundling GigaAM v4 (offline package) =="
  "$PYTHON" -c "import sys; sys.path.insert(0, 'src'); import local_models; print(local_models.download_model('gigaam_v4'))"
  mkdir -p "$DD/models"
  cp -f "models/gigaam-v4-e2e-rnnt-Q8_0.gguf" "$DD/models/"
fi

mkdir -p "$ROOT/dist"
rm -rf "$OUT"
mv "$DD" "$OUT"

if [ "$TAR" = 1 ]; then
  suffix="online"
  [ "$BUNDLE_MODEL" = 1 ] && suffix="offline"
  tar_path="$ROOT/dist/SkyslampWhisper-$VERSION-linux-x64-$suffix.tar.gz"
  rm -f "$tar_path"
  tar -C "$ROOT/dist" -czf "$tar_path" SkyslampWhisper
  echo "TAR: $tar_path ($(du -h "$tar_path" | cut -f1))"
fi

rm -rf "$SCRATCH"
echo "== BUILD DONE: $OUT =="
