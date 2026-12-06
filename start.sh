#!/usr/bin/env bash
# Start de Grensland-site op http://127.0.0.1:5057
set -euo pipefail

cd "$(dirname "$0")"

# Optionele lokale configuratie (staat in .gitignore), bijvoorbeeld
# DATABASE_URL=postgresql://... voor Supabase.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

PORT="${PORT:-5057}"
HOST="${HOST:-0.0.0.0}"

if [ -n "${DATABASE_URL:-}" ] || [ -n "${SUPABASE_DB_URL:-}" ]; then
  NEED_MODULES="import flask, yaml, psycopg"
  DB_LABEL="Postgres (DATABASE_URL)"
else
  NEED_MODULES="import flask, yaml"
  DB_LABEL="SQLite (data/dnd.sql)"
fi

if python3 -c "$NEED_MODULES" >/dev/null 2>&1; then
  PYTHON=python3
else
  if [ ! -d .venv ]; then
    echo "Benodigde modules niet gevonden — virtuele omgeving aanmaken in .venv …"
    python3 -m venv .venv
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r requirements.txt
  PYTHON=python
fi

echo "Grensland draait op http://${HOST}:${PORT}  (stop met Ctrl+C)"
echo "Database: ${DB_LABEL}"
if [ "$HOST" = "0.0.0.0" ]; then
  echo "Lokaal:  http://127.0.0.1:${PORT}"
  echo "In het netwerk: http://$(hostname -I 2>/dev/null | awk '{print $1}'):${PORT}"
fi
PORT="$PORT" HOST="$HOST" exec "$PYTHON" app.py
