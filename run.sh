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
ZIP_FLAG=""
if [ "${ALPR_FETCH_ZIP:-0}" = "1" ]; then
  ZIP_FLAG="--with-zip"   # single models.zip from ALPR_MODEL_ZIP (default: uupload bundle)
fi
if [ "${ALPR_FETCH_HEZAR:-0}" = "1" ]; then
  $PY scripts/fetch_models.py --with-hezar $ZIP_FLAG
else
  $PY scripts/fetch_models.py $ZIP_FLAG
fi

if [ "$MODE" = "dev" ]; then
  echo "==> dev mode: vite on :5173, api on :$PORT"
  (cd frontend && npm install --no-audit --no-fund && npm run dev) &
  exec $PY -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --reload --timeout-graceful-shutdown 3
fi

if [ ! -d frontend/dist ]; then
  echo "==> building dashboard"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

if [ "${ALPR_OFFLINE:-0}" = "1" ]; then
  echo "==> ALPR_OFFLINE=1: no network access will be attempted by the engine"
fi

echo "==> serving on http://0.0.0.0:$PORT  (dashboard at /)"
exec $PY -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --timeout-graceful-shutdown 3
