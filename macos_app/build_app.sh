#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_PATH="/Applications/Meme Tracker.app"
CONTENTS_DIR="$APP_PATH/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"

pkill -x MemeTrackerApp 2>/dev/null || true
pkill -f '[t]racker\.py.*--port 18420' 2>/dev/null || true
sleep 0.3

rm -rf "$APP_PATH"
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

cp "$SCRIPT_DIR/Info.plist" "$CONTENTS_DIR/Info.plist"
cp "$PROJECT_DIR/requirements.txt" "$RESOURCES_DIR/requirements.txt"

rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
    "$PROJECT_DIR/backend/" "$RESOURCES_DIR/backend/"

rsync -a --exclude '.DS_Store' \
    "$PROJECT_DIR/frontend/" "$RESOURCES_DIR/frontend/"

swiftc \
    -O \
    -framework AppKit \
    -framework AVFoundation \
    "$SCRIPT_DIR/MenuBarApp.swift" \
    -o "$MACOS_DIR/MemeTrackerApp"

codesign --force --deep --sign - "$APP_PATH"

echo "Built self-contained app at $APP_PATH"
