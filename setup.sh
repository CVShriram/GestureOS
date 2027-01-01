#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if command -v python3.11 >/dev/null 2>&1; then
  PY_BIN="python3.11"
elif command -v python3.10 >/dev/null 2>&1; then
  PY_BIN="python3.10"
elif command -v python3 >/dev/null 2>&1; then
  PY_BIN="python3"
else
  echo "[ERROR] Python 3 was not found. Install Python 3.11 (recommended) and retry."
  exit 1
fi

echo "[INFO] Using: $PY_BIN"
"$PY_BIN" --version
"$PY_BIN" -c 'import sys; v=sys.version_info[:2]; print("[WARN] Python 3.10/3.11 recommended for mediapipe==0.10.21; detected %d.%d" % v) if v not in ((3,10),(3,11)) else None'

if [ ! -d ".venv" ]; then
  echo "[INFO] Creating virtual environment in .venv ..."
  "$PY_BIN" -m venv .venv
fi

echo "[INFO] Installing dependencies..."
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt

echo
echo "[OK] Setup complete."
echo "Run:"
echo "  source .venv/bin/activate"
echo "  python main.py"