#!/usr/bin/env bash
set -euo pipefail

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_dir="/opt/medigenie/backups/${timestamp}"
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"

tar -C /opt/medigenie -czf "$backup_dir/backend-source-config.tgz" backend
chmod 600 "$backup_dir/backend-source-config.tgz"
docker image inspect backend-backend > "$backup_dir/backend-image-inspect.json"

mongo_uri="$(docker inspect medigenie-backend-prod --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^MONGO_URL=//p')"
database_name="$(docker inspect medigenie-backend-prod --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^DB_NAME=//p')"
test -n "$mongo_uri"
test -n "$database_name"

docker exec medigenie-mongodb mongodump --quiet --uri "$mongo_uri" --db "$database_name" --archive=/tmp/medigenie-predeploy.archive --gzip
docker cp medigenie-mongodb:/tmp/medigenie-predeploy.archive "$backup_dir/mongodb.archive.gz"
docker exec medigenie-mongodb rm -f /tmp/medigenie-predeploy.archive
chmod 600 "$backup_dir/mongodb.archive.gz"

restore_database="medigenie_restore_verify_${timestamp}"
docker cp "$backup_dir/mongodb.archive.gz" medigenie-mongodb:/tmp/restore.archive.gz
docker exec medigenie-mongodb mongorestore --quiet --uri "$mongo_uri" --archive=/tmp/restore.archive.gz --gzip --nsFrom "${database_name}.*" --nsTo "${restore_database}.*"
original_count="$(docker exec medigenie-mongodb mongosh "$mongo_uri" --quiet --eval "db.getSiblingDB('${database_name}').getCollectionNames().length")"
restored_count="$(docker exec medigenie-mongodb mongosh "$mongo_uri" --quiet --eval "db.getSiblingDB('${restore_database}').getCollectionNames().length")"
test "$original_count" = "$restored_count"
docker exec medigenie-mongodb mongosh "$mongo_uri" --quiet --eval "db.getSiblingDB('${restore_database}').dropDatabase()" >/dev/null
docker exec medigenie-mongodb rm -f /tmp/restore.archive.gz

sha256sum "$backup_dir"/* > "$backup_dir/SHA256SUMS"
printf 'BACKUP=%s\nCOLLECTIONS=%s\n' "$backup_dir" "$original_count"
ls -lh "$backup_dir"
