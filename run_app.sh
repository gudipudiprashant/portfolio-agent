#!/bin/zsh
# ./run_app.sh  -> starts the local portfolio web app on http://localhost:8000 (PORT=xxxx to change)
cd "$(dirname "$0")" || exit 1
command -v claude >/dev/null || { echo "The claude CLI is not on PATH; the thesis check needs it."; exit 1; }
( sleep 1; open "http://localhost:${PORT:-8000}" ) &
exec python3 -m app.server
