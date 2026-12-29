# syntax=docker/dockerfile:1

# --- Stage 1: Build Vite/React frontend ---
FROM node:22-slim AS web-builder
WORKDIR /app/web

COPY web/package*.json ./
RUN npm ci

COPY web/ ./
RUN npm run build

# --- Stage 2: Python runtime + FastAPI server ---
FROM python:3.12-slim AS runtime

# Local defaults only — MUST be overridden in staging/production
# (set SAATHI_ENV=production, AUTH_REQUIRED=true, AUTH_SECRET, SAATHI_TOKEN_ISSUER_KEY,
# and SAATHI_AGENT_MODE=gemini_live; keep ALLOW_AUTO_MODE=false until release gates pass).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    SAATHI_ENV=local \
    ALLOW_AUTO_MODE=false \
    ALLOW_FIXTURE_MODE=false \
    SAATHI_AGENT_MODE=deterministic \
    PATH="/app/server/.venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /usr/local/bin/

WORKDIR /app/server

COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

COPY server/app ./app
COPY --from=web-builder /app/web/dist /app/web/dist

RUN groupadd --system saathi \
    && useradd --system --gid saathi --create-home --home-dir /home/saathi saathi \
    && chown -R saathi:saathi /app

USER saathi

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; port = os.environ.get('PORT', '8080'); urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz', timeout=3)"]

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 30 --ws-ping-timeout 20"]
