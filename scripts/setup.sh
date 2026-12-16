#!/usr/bin/env bash
# MTEJA AI local development setup script
set -e

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "Setting up MTEJA AI..."

if [ ! -f backend/.env ]; then
  cp backend/.env.example backend/.env
  echo "Created backend/.env from backend/.env.example (edit SECRET_KEY and DATABASE_URL)."
fi

if [ ! -f frontend/.env ]; then
  cp frontend/.env.example frontend/.env
  echo "Created frontend/.env from frontend/.env.example."
fi

python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt

cd frontend
npm install
cd "$ROOT_DIR"

echo "Setup complete."
echo "Next: set backend/.env SECRET_KEY + DATABASE_URL, start Postgres, then run ./scripts/dev.sh"
