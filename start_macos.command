#!/bin/bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="$HOME/Library/Application Support/PlexCurator"
VENV_DIR="$DATA_DIR/.venv"

find_python() {
  for cand in \
    /opt/homebrew/bin/python3.13 \
    /opt/homebrew/bin/python3.12 \
    /opt/homebrew/bin/python3.11 \
    /usr/local/bin/python3.13 \
    /usr/local/bin/python3.12 \
    /usr/local/bin/python3.11 \
    python3.13 \
    python3.12 \
    python3.11 \
    python3; do
    if command -v "$cand" >/dev/null 2>&1; then
      echo "$(command -v "$cand")"
      return 0
    fi
  done
  return 1
}

if [ ! -x "$VENV_DIR/bin/python" ]; then
  PY_BIN="$(find_python || true)"
  if [ -z "$PY_BIN" ]; then
    echo "Python 3.11+ não encontrado. Instale com: brew install python@3.12"
    exit 1
  fi
  echo "Criando ambiente Python local em $VENV_DIR..."
  mkdir -p "$DATA_DIR"
  "$PY_BIN" -m venv "$VENV_DIR"
  "$VENV_DIR/bin/pip" install --upgrade pip
  "$VENV_DIR/bin/pip" install -r "$APP_DIR/requirements.txt"
fi

if [ ! -f "$APP_DIR/frontend/dist/index.html" ] && command -v npm >/dev/null 2>&1; then
  echo "Compilando interface web (frontend/dist)..."
  (cd "$APP_DIR/frontend" && npm ci && npm run build)
fi

cd "$APP_DIR"
exec "$VENV_DIR/bin/python" "$APP_DIR/desktop.py" "$@"
