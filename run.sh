#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
echo "Installing dependencies..."
pip install --no-cache-dir -r requirements.txt
echo "Starting NLP SQL demo..."
python app.py
