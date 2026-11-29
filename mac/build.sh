#!/bin/bash
set -euo pipefail

MAC_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$MAC_DIR/.." && pwd)"
BUILD_DIR="$MAC_DIR/build"
APP="$BUILD_DIR/TokCat.app"
SDK="${TOKCAT_SDK:-}"

if [ -z "$SDK" ]; then
  SDK="$(ls -d /Library/Developer/CommandLineTools/SDKs/MacOSX26*.sdk 2>/dev/null | sort -V | tail -1 || true)"
fi
if [ -z "$SDK" ] || [ ! -d "$SDK" ]; then
  SDK="$(xcrun --sdk macosx --show-sdk-path)"
fi
if [ ! -d "$SDK" ]; then
  echo "找不到可用的 macOS SDK。" >&2
  exit 1
fi

SWIFTC="$(xcrun --find swiftc)"
SOURCES=("$MAC_DIR"/Sources/*.swift)

echo "TokCat 原生 App"
echo "  SDK:    $SDK"
echo "  Swift:  $("$SWIFTC" --version 2>/dev/null | head -1)"
echo "  项目:   $ROOT"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

"$SWIFTC" \
  -sdk "$SDK" \
  -target arm64-apple-macosx26.0 \
  -swift-version 5 \
  -parse-as-library \
  -O \
  -framework AppKit \
  -framework SwiftUI \
  -framework WebKit \
  -o "$APP/Contents/MacOS/TokCatMenu" \
  "${SOURCES[@]}"

sed "s|__PROJECT_ROOT__|$ROOT|g" \
  "$MAC_DIR/Resources/Info.plist" > "$APP/Contents/Info.plist"

if [ -f "$MAC_DIR/Resources/TokCat.icns" ]; then
  cp "$MAC_DIR/Resources/TokCat.icns" "$APP/Contents/Resources/TokCat.icns"
fi

plutil -lint "$APP/Contents/Info.plist" >/dev/null
codesign --force --deep --sign - "$APP" >/dev/null
codesign --verify --deep --strict "$APP" >/dev/null

echo "已生成: $APP"
