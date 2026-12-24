# ── Frontend: React/Vite production bundle ──────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Runtime: API and queue worker share this image ──────────────────────
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin nexus

COPY pyproject.toml ./
COPY backend ./backend
COPY configs ./configs
COPY migrations ./migrations
COPY docker/entrypoint.sh /usr/local/bin/nexus-entrypoint
COPY --from=frontend /build/frontend/dist ./frontend/dist

RUN pip install --no-cache-dir -e ".[postgres,redis,integrations,deepagents]" \
    && chmod +x /usr/local/bin/nexus-entrypoint \
    && chmod -R a+rX /app \
    && mkdir -p /data \
    && chown -R nexus:nexus /data

EXPOSE 8000
VOLUME ["/data"]

ENTRYPOINT ["/usr/local/bin/nexus-entrypoint"]
CMD ["nexus", "serve", "--host", "0.0.0.0", "--port", "8000", "--workspace", "/data"]
