#!/bin/bash
# Double-click in Finder to start AirCopy. Keep this window open while you use it.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/aircopy ]; then echo "AirCopy isn't installed yet: double-click 'Install AirCopy.command' first."; read -n 1 -s -r; exit 1; fi
exec .venv/bin/aircopy --open
