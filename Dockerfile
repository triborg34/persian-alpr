# syntax=docker/dockerfile:1
# ---------- stage 1: build the React dashboard ----------
FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: runtime ----------
FROM python:3.11-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    ALPR_MODELS=/app/models \
    ALPR_DB=/data/alpr.db \
    ALPR_SNAPSHOTS=/data/snapshots

RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libglib2.0-0 ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-hezar.txt ./
ARG ORT_PACKAGE=onnxruntime
# set WITH_HEZAR=1 to also install the optional PyTorch/Hezar OCR models (~1 GB)
ARG WITH_HEZAR=0
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$ORT_PACKAGE" != "onnxruntime" ]; then \
         pip uninstall -y onnxruntime && pip install --no-cache-dir "$ORT_PACKAGE"; \
       fi \
    && if [ "$WITH_HEZAR" = "1" ]; then \
         pip install --no-cache-dir -r requirements-hezar.txt; \
       fi

COPY engine/ ./engine/
COPY backend/ ./backend/
COPY cli.py ./
COPY scripts/ ./scripts/
COPY fonts/ ./fonts/
COPY --from=ui /ui/dist ./frontend/dist

VOLUME ["/data"]
EXPOSE 8088

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8088/api/health',timeout=3).status==200 else 1)"

CMD ["sh", "-c", "python scripts/fetch_models.py && python -m uvicorn backend.main:app --host 0.0.0.0 --port 8088 --timeout-graceful-shutdown 3"]
