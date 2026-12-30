#!/usr/bin/env bash
# Remove a per-user install created by install.sh.
#
#   ./uninstall.sh           removes the program; keeps settings, API key, history,
#                            recordings and downloaded models in the install folder
#   ./uninstall.sh --purge   removes the whole install folder (all data too)
set -euo pipefail

PREFIX="${SKYSLAMP_PREFIX:-$HOME/.local}"
DEST="$PREFIX/opt/SkyslampWhisper"
PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

rm -f "$PREFIX/bin/skyslamp-whisper" "$PREFIX/share/applications/skyslamp-whisper.desktop"

if [ "$PURGE" = 1 ]; then
  rm -rf "$DEST"
  echo "Removed $DEST (including settings and history)."
  exit 0
fi

if [ -d "$DEST" ]; then
  rm -rf "$DEST/_internal" "$DEST/assets" \
         "$DEST/SkyslampWhisper" "$DEST/install.sh" "$DEST/uninstall.sh" \
         "$DEST/README.md" "$DEST/LICENSE" "$DEST/CHANGELOG.md" \
         "$DEST/THIRD-PARTY-NOTICES.md" "$DEST/API_KEY.example.txt"
  rm -f "$DEST/src/config.example.yaml" "$DEST/src/config_schema.yaml"
  echo "Skyslamp Whisper removed. Settings, API key, history, recordings and models kept in: $DEST"
  echo "Run with --purge to delete them too."
fi
