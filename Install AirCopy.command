#!/bin/bash
# Double-click in Finder to install AirCopy on this Mac (creates .venv, downloads the hand model).
cd "$(dirname "$0")" || exit 1
./scripts/install_unix.sh 2>&1 | tee install-log.txt
echo
echo "Next: allow Input Monitoring and Accessibility for Terminal in"
echo "System Settings > Privacy & Security, then double-click 'Start AirCopy.command'."
read -n 1 -s -r -p "Press any key to close this window"
