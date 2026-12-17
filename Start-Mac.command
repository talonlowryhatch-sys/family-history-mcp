#!/bin/bash
# Double-click to start the app. It opens in your browser; close this window (or press Ctrl+C) to stop it.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/family-history-app ]; then
  echo "Not installed yet. Double-click Install-Mac.command first."
  read -r -p "Press Return to close."
  exit 1
fi
.venv/bin/family-history-app "$@"
