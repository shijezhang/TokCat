#!/bin/bash
set -euo pipefail

MAC_DIR="$(cd "$(dirname "$0")" && pwd)"
"$MAC_DIR/build.sh"

TARGET_DIR="$HOME/Applications"
TARGET="$TARGET_DIR/TokCat.app"
mkdir -p "$TARGET_DIR"
rm -rf "$TARGET"
cp -R "$MAC_DIR/build/TokCat.app" "$TARGET"

echo "已安装: $TARGET"
echo "手动启动: open \"$TARGET\""
open "$TARGET"
