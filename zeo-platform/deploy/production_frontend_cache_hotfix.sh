#!/usr/bin/env bash
set -euo pipefail

release="$HOME/medigenie-frontend-cache-hotfix.tgz"
stage="$HOME/deployment-staging/frontend-cache-hotfix-$(date -u +%Y%m%dT%H%M%SZ)"
target="$HOME/domains/medigenie.in/public_html"

test -f "$release"
test -d "$target"
mkdir -p "$stage"
tar -xzf "$release" -C "$stage"
test -s "$stage/index.html"
test -s "$stage/asset-manifest.json"
test -s "$stage/.htaccess"
grep -Rqs 'https://api.medigenie.in' "$stage/static/js"
grep -qs 'main.8082aa45.js' "$stage/asset-manifest.json"

rsync -a --delete --exclude='.builds/' "$stage/" "$target/"
test -s "$target/index.html"
test -s "$target/.htaccess"
grep -qs 'main.8082aa45.js' "$target/asset-manifest.json"
printf 'FRONTEND_CACHE_HOTFIX_DEPLOYED=%s\n' "$(date -u +%Y%m%dT%H%M%SZ)"
