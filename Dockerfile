# Compile static assets on the build host even for cross-platform builds.
FROM --platform=$BUILDPLATFORM node:20-alpine AS webbuild
ARG NPM_REGISTRY=https://registry.npmjs.org
WORKDIR /build
RUN npm config set registry "$NPM_REGISTRY" && npm i -g pnpm@9
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm config set registry "$NPM_REGISTRY" && pnpm install --frozen-lockfile
COPY web/ .
RUN pnpm build

FROM python:3.12-slim
ARG VERSION=0.13.0
LABEL org.opencontainers.image.title="AppDials" \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.source="https://github.com/TNT-Likely/AppDials"

# OpenSSL signs provider requests. rclone handles optional remote backups.
RUN apt-get update && apt-get install -y --no-install-recommends openssl tzdata rclone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY packages/ packages/
COPY src/ src/
COPY alembic/ alembic/
COPY LICENSE alembic.ini server.py cli.py ./
COPY --from=webbuild /build/dist static/

ENV APP_VERSION=${VERSION} \
    APPDIALS_DATA_DIR=/app/data \
    TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"

CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
