#!/bin/zsh
# ./run_app.sh  -> runs the app locally on http://localhost:8000 (PORT=xxxx to change)
# Needs DATABASE_URL (a Postgres or Neon connection string) and ANTHROPIC_API_KEY in the environment.
cd "$(dirname "$0")" || exit 1
[[ -n "$DATABASE_URL" ]] || { echo "Set DATABASE_URL to a Postgres connection string (e.g. a Neon dev branch)."; exit 1; }
[[ -n "$ANTHROPIC_API_KEY" ]] || { echo "Set ANTHROPIC_API_KEY."; exit 1; }
PY=python3; [[ -x .venv/bin/python ]] && PY=.venv/bin/python
$PY -c "import psycopg" 2>/dev/null || { echo "Install dependencies first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
( sleep 1; open "http://localhost:${PORT:-8000}" ) &
HOST=127.0.0.1 exec $PY -m app.server
