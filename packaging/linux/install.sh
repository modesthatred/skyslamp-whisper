#!/usr/bin/env bash
# Per-user install of Skyslamp Whisper (no root required).
#
#   ./install.sh                       installs to ~/.local/opt/SkyslampWhisper,
#                                      adds ~/.local/bin/skyslamp-whisper and a desktop entry
#   SKYSLAMP_PREFIX=/some/dir ./install.sh   custom prefix (default: ~/.local)
#
# Settings, API key, history, recordings and downloaded models stay inside the
# install folder and are preserved when install.sh is run again from a newer release.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${SKYSLAMP_PREFIX:-$HOME/.local}"
DEST="$PREFIX/opt/SkyslampWhisper"
BIN_DIR="$PREFIX/bin"
APPS_DIR="$PREFIX/share/applications"

if [ "$SRC" = "$DEST" ]; then
  echo "Already running from $DEST - skipping the copy."
else
  mkdir -p "$DEST"
  BACKUP="$(mktemp)"
  HAD_CFG=0
  if [ -f "$DEST/src/config.yaml" ]; then
    cp "$DEST/src/config.yaml" "$BACKUP"
    HAD_CFG=1
  fi
  cp -a "$SRC/." "$DEST/"
  if [ "$HAD_CFG" = 1 ]; then
    cp "$BACKUP" "$DEST/src/config.yaml"
  fi
  rm -f "$BACKUP"
fi
chmod +x "$DEST/SkyslampWhisper" "$DEST/install.sh" "$DEST/uninstall.sh"

mkdir -p "$BIN_DIR" "$APPS_DIR"
ln -sfn "$DEST/SkyslampWhisper" "$BIN_DIR/skyslamp-whisper"

cat > "$APPS_DIR/skyslamp-whisper.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Skyslamp Whisper
Comment=Local dictation in the system tray (RU/EN)
Exec="$DEST/SkyslampWhisper"
Path=$DEST
Icon=$DEST/assets/app-icon.png
Terminal=false
Categories=Utility;AudioVideo;Audio;
StartupNotify=false
EOF

echo "Skyslamp Whisper installed to: $DEST"
echo "Command:  $BIN_DIR/skyslamp-whisper"
echo "Desktop:  $APPS_DIR/skyslamp-whisper.desktop"
echo "Launch:   $DEST/SkyslampWhisper  (or pick «Skyslamp Whisper» in the app menu)"
echo
echo "If the app reports a missing PortAudio library, install it once:"
echo "  Debian/Ubuntu: sudo apt install libportaudio2 libxcb-cursor0 libxkbcommon-x11-0"
