#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_SUPPORT="$HOME/Library/Application Support/MemeTracker"
VENV_DIR="$APP_SUPPORT/venv"

find_python() {
    for candidate in \
        "$(command -v python3.11 2>/dev/null || true)" \
        "$(command -v python3.12 2>/dev/null || true)" \
        "/opt/homebrew/bin/python3.11" \
        "/opt/homebrew/bin/python3.12" \
        "/usr/local/bin/python3.11" \
        "/usr/local/bin/python3.12" \
        "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11" \
        "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12"; do
        if [ -n "$candidate" ] && [ -x "$candidate" ]; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

if ! command -v swiftc >/dev/null 2>&1; then
    echo "ERROR: Xcode Command Line Tools are required to compile the Mac menu-bar app."
    echo "Run: xcode-select --install"
    exit 1
fi

PYTHON_BIN="$(find_python || true)"
if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: Python 3.11 or 3.12 is required for MediaPipe wheels."
    if command -v brew >/dev/null 2>&1; then
        echo "Install via Homebrew: brew install python@3.11"
    fi
    exit 1
fi

echo "Using Python: $PYTHON_BIN"
mkdir -p "$APP_SUPPORT/memes" "$HOME/Library/Logs/MemeTracker"

if [ ! -x "$VENV_DIR/bin/python3" ]; then
    echo "Creating isolated Python environment at $VENV_DIR..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

echo "Installing Python dependencies..."
"$VENV_DIR/bin/python3" -m pip install --upgrade pip
"$VENV_DIR/bin/python3" -m pip install -r "$SCRIPT_DIR/requirements.txt"

echo "Building /Applications/Meme Tracker.app..."
chmod +x "$SCRIPT_DIR/macos_app/build_app.sh"
"$SCRIPT_DIR/macos_app/build_app.sh"

echo ""
echo "Setup complete!"
echo "1. Open 'Meme Tracker' from /Applications or Spotlight."
echo "2. If you want Virtual Camera output in Zoom/Discord/Meet:"
echo "   - Install OBS Studio 30+ (brew install --cask obs)"
echo "   - Open OBS once -> Start Virtual Camera -> Stop Virtual Camera -> quit OBS"
echo "   - Enable OBS under System Settings -> General -> Login Items & Extensions -> Camera Extensions"
