#!/usr/bin/env bash
# Wrap the PyInstaller one-file binary dist/OilApp into dist/OilApp-<arch>.AppImage.
#
# Usage: packaging/appimage/build_appimage.sh <path-to-OilApp-binary> <output-dir>
# Needs: appimagetool (set APPIMAGETOOL to its path, or it is downloaded).
set -euo pipefail

BIN="${1:?usage: build_appimage.sh <OilApp binary> <output dir>}"
OUT="${2:?usage: build_appimage.sh <OilApp binary> <output dir>}"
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

# Icon: a plain placeholder PNG, generated with the Python standard library so
# no image tools are needed. appimagetool requires an icon named in the .desktop.
python3 - "$APPDIR/OilApp.png" <<'PY'
import struct, sys, zlib
w = h = 256
rows = b"".join(b"\x00" + b"\x2f\x6b\xa8" * w for _ in range(h))  # solid blue
def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
png = (b"\x89PNG\r\n\x1a\n"
       + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
       + chunk(b"IDAT", zlib.compress(rows, 9))
       + chunk(b"IEND", b""))
open(sys.argv[1], "wb").write(png)
PY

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
