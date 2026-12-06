#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "${PYTHON_BIN}" ]]; then
  if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
  else
    PYTHON_BIN="python3"
  fi
fi

echo "==> Running Django database migrations..."
"${PYTHON_BIN}" manage.py migrate --noinput

echo "==> Collecting static assets..."
"${PYTHON_BIN}" manage.py collectstatic --noinput

echo "==> Loading reproducible demo dataset (offline, idempotent)..."
"${PYTHON_BIN}" manage.py load_demo_data

echo "==> GCP demo database initialization complete."
