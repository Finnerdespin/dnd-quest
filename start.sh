#!/usr/bin/env bash
# Start de Grensland-site op http://127.0.0.1:5057
set -euo pipefail

cd "$(dirname "$0")"

PORT="${PORT:-5057}"
HOST="${HOST:-0.0.0.0}"

if python3 -c "import flask, yaml" >/dev/null 2>&1; then
  PYTHON=python3
else
  if [ ! -d .venv ]; then
    echo "Flask/PyYAML niet gevonden — virtuele omgeving aanmaken in .venv …"
    python3 -m venv .venv
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r requirements.txt
  PYTHON=python
fi

echo "Grensland draait op http://${HOST}:${PORT}  (stop met Ctrl+C)"
if [ "$HOST" = "0.0.0.0" ]; then
  echo "Lokaal:  http://127.0.0.1:${PORT}"
  echo "In het netwerk: http://$(hostname -I 2>/dev/null | awk '{print $1}'):${PORT}"
fi
PORT="$PORT" HOST="$HOST" exec "$PYTHON" app.py
