#!/usr/bin/env bash
set -euo pipefail

release="$HOME/medigenie-frontend-release.tgz"
stage="$HOME/deployment-staging/frontend-20260813T1237Z"
target="$HOME/domains/medigenie.in/public_html"

test -f "$release"
test -d "$target"
mkdir -p "$stage"
tar -xzf "$release" -C "$stage"
test -s "$stage/index.html"
test -s "$stage/asset-manifest.json"
grep -Rqs 'https://api.medigenie.in' "$stage/static/js"

rsync -a --delete --exclude='.htaccess' --exclude='.builds/' "$stage/" "$target/"
test -s "$target/index.html"
test -s "$target/asset-manifest.json"
printf 'FRONTEND_DEPLOYED=%s\n' "$(date -u +%Y%m%dT%H%M%SZ)"
