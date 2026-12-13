#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "[PiHID] Pulling latest main..."
git pull --ff-only origin main

echo "[PiHID] Deploying bridge files (USB HID stays connected)..."
sudo python3 "$REPO_DIR/scripts/deploy.py" --bridge-only
