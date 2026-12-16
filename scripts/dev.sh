#!/usr/bin/env bash
# MTEJA AI development runner (local processes)
set -e

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ "${1:-}" = "docker" ]; then
  echo "Starting MTEJA AI with docker compose..."
  docker compose up --build
  exit 0
fi

echo "Starting backend (uvicorn) and frontend (vite)..."
echo "Ensure Postgres is running and backend/.env is configured."

(cd "$ROOT_DIR/backend" && source .venv/bin/activate 2>/dev/null || true && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000) &
BACKEND_PID=$!

(cd "$ROOT_DIR/frontend" && npm run dev -- --host 0.0.0.0 --port 5173) &
FRONTEND_PID=$!

trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true' EXIT INT TERM
wait
