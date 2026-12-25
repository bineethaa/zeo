#!/usr/bin/env bash
set -euo pipefail

cd /opt/medigenie/backend
docker run --rm --env-file .env.production --network backend_medigenie-network backend-backend python -c 'import server; print("import-ok")'
docker compose -f docker-compose.prod.yml up -d --no-deps backend

for _ in $(seq 1 30); do
  code="$(curl -sS -o /tmp/medigenie-readiness.json -w '%{http_code}' http://127.0.0.1:8000/api/readiness || true)"
  if [ "$code" = "200" ]; then
    cat /tmp/medigenie-readiness.json
    echo
    exit 0
  fi
  sleep 2
done

echo "READINESS_FAILED"
cat /tmp/medigenie-readiness.json 2>/dev/null || true
docker logs --tail 120 medigenie-backend-prod
exit 1
