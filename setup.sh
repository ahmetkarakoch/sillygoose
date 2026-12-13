#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_SUPPORT="$HOME/Library/Application Support/MemeTracker"
VENV_DIR="$APP_SUPPORT/venv"

ensure_brew_in_path() {
    if ! command -v brew >/dev/null 2>&1; then
        if [ -x /opt/homebrew/bin/brew ]; then
            eval "$(/opt/homebrew/bin/brew shellenv)"
        elif [ -x /usr/local/bin/brew ]; then
            eval "$(/usr/local/bin/brew shellenv)"
        fi
    fi
}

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

ensure_brew_in_path

# 1. Ensure Xcode Command Line Tools (swiftc)
if ! command -v swiftc >/dev/null 2>&1; then
    echo "Xcode Command Line Tools not found. Launching installer..."
    xcode-select --install || true
    echo "Finish the Apple Command Line Tools install popup, then re-run this command."
    exit 1
fi

# 2. Ensure Python 3.11 / 3.12 (auto-install via Homebrew if missing)
PYTHON_BIN="$(find_python || true)"
if [ -z "$PYTHON_BIN" ]; then
    if command -v brew >/dev/null 2>&1; then
        echo "Installing Python 3.11 via Homebrew..."
        brew install python@3.11
        PYTHON_BIN="$(find_python || true)"
    fi
fi

if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: Python 3.11 or 3.12 is required (install with: brew install python@3.11)."
    exit 1
fi

# 3. Ensure OBS Studio (provides macOS Virtual Camera driver)
if [ ! -d "/Applications/OBS.app" ] && command -v brew >/dev/null 2>&1; then
    echo "Installing OBS Studio (provides macOS Virtual Camera driver)..."
    brew install --cask obs || echo "WARNING: Could not auto-install OBS; install from https://obsproject.com for virtual camera support."
fi

echo "Using Python: $PYTHON_BIN"
mkdir -p "$APP_SUPPORT/memes" "$HOME/Library/Logs/MemeTracker"

if [ ! -x "$VENV_DIR/bin/python3" ]; then
    echo "Creating isolated Python environment at $VENV_DIR..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

echo "Installing AI & tracking packages..."
"$VENV_DIR/bin/python3" -m pip install --upgrade pip
"$VENV_DIR/bin/python3" -m pip install -r "$SCRIPT_DIR/requirements.txt"

echo "Building /Applications/Meme Tracker.app..."
chmod +x "$SCRIPT_DIR/macos_app/build_app.sh"
"$SCRIPT_DIR/macos_app/build_app.sh"

echo ""
echo "Setup complete! /Applications/Meme Tracker.app is ready."

if systemextensionsctl list 2>/dev/null | grep -q "obs-studio.mac-camera-extension.*activated enabled"; then
    echo "OBS Virtual Camera extension is active. Launching Meme Tracker..."
    open -a "Meme Tracker"
else
    echo ""
    echo "One last macOS step for Virtual Camera (only once):"
    echo "  1. Open OBS -> click 'Start Virtual Camera' -> click 'Stop Virtual Camera' -> quit OBS."
    echo "  2. In System Settings -> General -> Login Items & Extensions -> Camera Extensions -> toggle OBS ON."
    echo "  3. Open Meme Tracker from Applications (or Spotlight)."
    if [ -d "/Applications/OBS.app" ]; then
        open -a OBS || true
    fi
fi
