#!/usr/bin/env bash
set -euo pipefail

cd /opt/medigenie/backend
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
previous_image="medigenie-backend-predeploy:${timestamp}"
docker tag backend-backend "$previous_image"
printf '%s\n' "$previous_image" > /opt/medigenie/backups/LAST_BACKEND_ROLLBACK_IMAGE

tar -xzf /tmp/medigenie-backend-release.tgz -C /opt/medigenie/backend
mkdir -p static storage/patient_documents
chmod 700 storage storage/patient_documents

if ! grep -q '^APP_ENV=' .env.production; then
  printf '\nAPP_ENV=production\n' >> .env.production
fi
if ! grep -q '^FIELD_ENCRYPTION_KEYS=' .env.production; then
  field_key="$(docker exec medigenie-backend-prod python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
  printf 'FIELD_ENCRYPTION_KEYS=v1:%s\nFIELD_ENCRYPTION_ACTIVE_VERSION=v1\n' "$field_key" >> .env.production
fi
if ! grep -q '^UPLOAD_ROOT=' .env.production; then
  printf 'UPLOAD_ROOT=/app/storage\n' >> .env.production
fi
chmod 600 .env.production

if ! grep -q 'storage/patient_documents:/app/storage/patient_documents' docker-compose.prod.yml; then
  sed -i '\|./static:/app/static|a\      - ./storage/patient_documents:/app/storage/patient_documents' docker-compose.prod.yml
fi

docker compose -f docker-compose.prod.yml config --quiet
printf 'PREPARED=%s\n' "$timestamp"
