#!/usr/bin/env bash
# AirCopy - update an existing macOS/Linux install in place (keeps .venv, settings and pairings).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo "No .venv here. Run scripts/install_unix.sh instead."; exit 1; }
pkill -f "bin/aircopy" 2>/dev/null || true  # the running agent only, never this script
.venv/bin/python -m pip uninstall -y opencv-python opencv-contrib-python
.venv/bin/python -m pip install -e .
.venv/bin/python -c "import cv2, mediapipe, tkinterdnd2, tkinter; print('cv2', cv2.__version__, '| mediapipe', mediapipe.__version__, '| drop panel library OK')"
echo
echo "Update complete. Start with: .venv/bin/aircopy --open"
echo "For screen edges, allow Input Monitoring and Accessibility for your terminal app"
echo "(System Settings > Privacy & Security), then restart AirCopy."
