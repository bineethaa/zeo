#!/usr/bin/env bash
set -euo pipefail

cd /opt/medigenie/backend
compose_file="docker-compose.prod.yml"
if ! grep -q 'middlewares=medigenie-security@docker' "$compose_file"; then
  sed -i '\|traefik.http.services.backend.loadbalancer.server.port=8000|a\      - "traefik.http.routers.backend.middlewares=medigenie-security@docker"\n      - "traefik.http.middlewares.medigenie-security.headers.stsSeconds=31536000"\n      - "traefik.http.middlewares.medigenie-security.headers.stsIncludeSubdomains=true"\n      - "traefik.http.middlewares.medigenie-security.headers.contentTypeNosniff=true"\n      - "traefik.http.middlewares.medigenie-security.headers.frameDeny=true"\n      - "traefik.http.middlewares.medigenie-security.headers.referrerPolicy=strict-origin-when-cross-origin"\n      - "traefik.http.middlewares.medigenie-security.headers.permissionsPolicy=camera=(), microphone=(), geolocation=()"' "$compose_file"
fi
docker compose -f "$compose_file" config --quiet
docker compose -f "$compose_file" up -d --no-deps backend
