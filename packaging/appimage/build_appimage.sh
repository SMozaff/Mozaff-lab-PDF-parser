#!/usr/bin/env bash
# Wrap the PyInstaller one-file binary dist/OilApp into dist/OilApp-<arch>.AppImage.
#
# Usage: packaging/appimage/build_appimage.sh <path-to-OilApp-binary> <output-dir>
# Needs: appimagetool (set APPIMAGETOOL to its path, or it is downloaded).
set -euo pipefail

BIN="${1:?usage: build_appimage.sh <OilApp binary> <output dir> <icon png>}"
OUT="${2:?usage: build_appimage.sh <OilApp binary> <output dir> <icon png>}"
ICON="${3:?usage: build_appimage.sh <OilApp binary> <output dir> <icon png>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ARCH="${ARCH:-x86_64}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
APPDIR="$WORK/OilApp.AppDir"

mkdir -p "$APPDIR/usr/bin"
cp "$BIN" "$APPDIR/usr/bin/OilApp"
chmod +x "$APPDIR/usr/bin/OilApp"

cp "$HERE/OilApp.desktop" "$APPDIR/OilApp.desktop"
cp "$HERE/AppRun" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"

# Icon: the app icon (assets/icon.png), named as the .desktop file expects.
cp "$ICON" "$APPDIR/OilApp.png"

TOOL="${APPIMAGETOOL:-}"
if [ -z "$TOOL" ]; then
  TOOL="$WORK/appimagetool"
  curl -fsSL -o "$TOOL" \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage"
  chmod +x "$TOOL"
fi

mkdir -p "$OUT"
# APPIMAGE_EXTRACT_AND_RUN lets appimagetool run on machines without FUSE
# (such as CI runners).
ARCH="$ARCH" APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" "$OUT/OilApp-$ARCH.AppImage"
echo "built: $OUT/OilApp-$ARCH.AppImage"
