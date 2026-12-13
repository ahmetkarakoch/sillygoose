#!/bin/bash
set -euo pipefail

REPO_URL="https://github.com/ahmetkarakoch/sillygoose.git"

echo "=== Silly Goose (Meme Tracker) One-Command Installer ==="

# Ensure Homebrew (and Xcode Command Line Tools) are available
if ! command -v brew >/dev/null 2>&1; then
    echo "Installing Homebrew (and Apple Command Line Tools)..."
    NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    if [ -x /opt/homebrew/bin/brew ]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
    elif [ -x /usr/local/bin/brew ]; then
        eval "$(/usr/local/bin/brew shellenv)"
    fi
fi

if ! command -v git >/dev/null 2>&1; then
    echo "Installing git..."
    brew install git
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Downloading Silly Goose..."
git clone --depth 1 "$REPO_URL" "$TMP_DIR/sillygoose"
chmod +x "$TMP_DIR/sillygoose/setup.sh"
"$TMP_DIR/sillygoose/setup.sh"
