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

# OpenVINO EP is a separate wheel that REPLACES onnxruntime; fail loudly, not at the first frame.
case "${ALPR_PROVIDER:-auto}" in
  openvino|ov|intel)
    if ! $PY -c "import onnxruntime as o; raise SystemExit(0 if 'OpenVINOExecutionProvider' in o.get_available_providers() else 1)" 2>/dev/null; then
      PYPYVER=$($PY -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo "?")
      case "$PYPYVER" in
        3.1[4-9]*|3.[2-9][0-9]*|4.*)
          echo "    ALPR_PROVIDER=$ALPR_PROVIDER needs the OpenVINO EP, and Intel publishes no"
          echo "    wheel for Python $PYPYVER (the EP stops at 3.13)."
          echo "    Either run 3.13 for the ~2x speed-up, or drop ALPR_PROVIDER and use the CPU EP." ;;
        *)
          echo "    ALPR_PROVIDER=$ALPR_PROVIDER but the OpenVINO EP is missing. Install it with:"
          echo "      pip uninstall -y onnxruntime && pip install -r requirements-openvino.txt" ;;
      esac
      exit 1
    fi
    echo "==> OpenVINO EP ready (device: ${ALPR_OV_DEVICE:-CPU})"
    ;;
esac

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
