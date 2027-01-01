#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  echo "[ERROR] .venv not found. Run: bash setup.sh"
  exit 1
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python main.py