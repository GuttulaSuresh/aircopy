#!/usr/bin/env bash
# AirCopy - macOS / Linux installer (run from the repo root)
set -euo pipefail
PY=${PYTHON:-python3.12}
command -v "$PY" >/dev/null || PY=python3
if [[ "$(uname)" == "Linux" ]] && ! command -v wl-copy >/dev/null && ! command -v xclip >/dev/null; then
  echo "Note: install wl-clipboard (Wayland) or xclip (X11) for images/files: sudo apt install wl-clipboard xclip python3-tk"
fi
"$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[window]"
.venv/bin/aircopy setup || true
echo
echo "Done. Start AirCopy with:  .venv/bin/aircopy --open"
if [[ "$(uname)" == "Darwin" ]]; then
  echo "macOS: allow Camera and Accessibility for your terminal in System Settings > Privacy & Security, then restart AirCopy."
fi
