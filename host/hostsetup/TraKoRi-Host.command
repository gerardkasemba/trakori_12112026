#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Install it, then run TraKoRi again."
  exit 1
fi
if ! command -v lpadmin >/dev/null 2>&1; then
  echo "CUPS is not installed. On Linux, install the cups package, then run TraKoRi again."
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements-host.txt
fi
echo "TraKoRi host is starting. On this computer open http://localhost:8080"
echo "Leave this window open. Closing it stops the agent."
exec .venv/bin/python -m trakori
