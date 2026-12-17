#!/bin/bash
# Double-click to install. Creates a private Python environment in this folder,
# installs the app into it, then asks where your .ged file is.
cd "$(dirname "$0")" || exit 1
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/ and double-click this file again."
  read -r -p "Press Return to close."
  exit 1
fi
echo "Using $($PY --version)"
[ -d .venv ] || "$PY" -m venv .venv || { read -r -p "Could not create .venv. Press Return to close."; exit 1; }
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e . || { read -r -p "Install failed (see above). Press Return to close."; exit 1; }
.venv/bin/python scripts/setup_local.py
read -r -p "Press Return to close."
