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

# Pin both tool and embedded runtime; appimagetool otherwise downloads a
# moving runtime even when its own executable is versioned.
TOOL_VERSION=1.9.1
RUNTIME_VERSION=20251108
case "$ARCH" in
  x86_64)
    TOOL_SHA=ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0
    RUNTIME_SHA=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d ;;
  aarch64)
    TOOL_SHA=f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158
    RUNTIME_SHA=00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444 ;;
  armhf)
    TOOL_SHA=42b61cba5495d8aaf418a5c9a015a49b85ad92efabcbd3c341f1540440e4e23d
    RUNTIME_SHA=e9060d37577b8a29914ec12d8740add24e19ff29012fb1fa0f60daf62db0688d ;;
  i686)
    TOOL_SHA=7ad9ff47c203aae0149b18f6df9e3018b2e2f470ea644a0413e3ded39e9e3bdb
    RUNTIME_SHA=e72ea0b140a0a16e680713238a6f30aad278b62c4ca17919c554864124515498 ;;
  *) echo "Unsupported AppImage architecture: $ARCH" >&2; exit 1 ;;
esac

download_verified() {
  local url="$1" destination="$2" digest="$3"
  curl -fsSL -o "$destination" "$url"
  printf '%s  %s\n' "$digest" "$destination" | sha256sum -c -
}

# Explicit local overrides are trusted by the caller, not used by CI.
TOOL="${APPIMAGETOOL:-}"
if [ -z "$TOOL" ]; then
  TOOL="$WORK/appimagetool"
  download_verified "https://github.com/AppImage/appimagetool/releases/download/$TOOL_VERSION/appimagetool-${ARCH}.AppImage" "$TOOL" "$TOOL_SHA"
  chmod +x "$TOOL"
fi

RUNTIME="${APPIMAGE_RUNTIME_FILE:-}"
if [ -z "$RUNTIME" ]; then
  RUNTIME="$WORK/runtime"
  download_verified "https://github.com/AppImage/type2-runtime/releases/download/$RUNTIME_VERSION/runtime-${ARCH}" "$RUNTIME" "$RUNTIME_SHA"
fi

mkdir -p "$OUT"
# APPIMAGE_EXTRACT_AND_RUN lets appimagetool run on machines without FUSE
# (such as CI runners).
ARCH="$ARCH" APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --runtime-file "$RUNTIME" --no-appstream "$APPDIR" "$OUT/OilApp-$ARCH.AppImage"
echo "built: $OUT/OilApp-$ARCH.AppImage"
