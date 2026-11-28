#!/usr/bin/env bash
# One-command launcher for the Persian ALPR system (CPU only, no GPU needed).
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
PORT=${PORT:-8088}
MODE=${1:-serve}

echo "==> checking Python packages"
$PY - <<'EOF' || { echo "installing requirements…"; $PY -m pip install -r requirements.txt; }
import importlib
for m in ("fastapi","uvicorn","onnxruntime","cv2","numpy","multipart","huggingface_hub"):
    importlib.import_module(m)
EOF

echo "==> fetching models"
$PY scripts/fetch_models.py

if [ "$MODE" = "dev" ]; then
  echo "==> dev mode: vite on :5173, api on :$PORT"
  (cd frontend && npm install --no-audit --no-fund && npm run dev) &
  exec $PY -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --reload
fi

if [ ! -d frontend/dist ]; then
  echo "==> building dashboard"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

echo "==> serving on http://0.0.0.0:$PORT  (dashboard at /)"
exec $PY -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT"
