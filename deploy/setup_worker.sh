#!/usr/bin/env bash
# One-time setup on a worker VM (Debian/Ubuntu LXC). Run as root inside the project folder.
set -euo pipefail
apt-get update
apt-get install -y --no-install-recommends python3 python3-venv tesseract-ocr
python3 -m venv .venv
.venv/bin/pip install --no-cache-dir -r requirements.txt
echo "Worker ready. Start with: .venv/bin/python worker.py worker_config.txt"
