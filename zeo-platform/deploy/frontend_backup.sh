#!/usr/bin/env bash
set -euo pipefail

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_dir="$HOME/deployment-backups/$timestamp"
mkdir -p "$backup_dir"
chmod 700 "$HOME/deployment-backups" "$backup_dir"
tar -C "$HOME/domains/medigenie.in" -czf "$backup_dir/frontend-public_html.tgz" public_html
sha256sum "$backup_dir/frontend-public_html.tgz" > "$backup_dir/SHA256SUMS"
printf 'BACKUP=%s\n' "$backup_dir"
ls -lh "$backup_dir"
