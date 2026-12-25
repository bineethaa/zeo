# Phase 9 deployment runbook

No production deployment may start until the focused security, migration, tenant, billing, upload, backup and rollback gates pass.

1. Copy `.env.production.example` to a secret-managed `.env.production`; never commit it. Generate independent JWT, integration and field-encryption keys. Validate CORS contains only exact HTTPS origins.
2. Take an encrypted `mongodump --oplog` backup and immutable storage snapshot. Record image digests, database version and active encryption key version. Verify the backup with a restore into an isolated database.
3. Run the consultation encryption migration first in staging. Confirm no `consultation_meetings.join_url` or `host_url` lacks the `mgenc:` prefix. Retain the prior key during rotation: `FIELD_ENCRYPTION_KEYS=v1:old,v2:new`, activate `v2`, migrate, verify, then retire v1 only after rollback expiry.
4. Build immutable images, scan dependencies/images, start Mongo, backend, worker and frontend, then require `/api/readiness` success. TLS terminates at the reverse proxy using `deploy/nginx.conf.example` adapted to the real domains.
5. Persistent volumes are mandatory for Mongo, `/app/storage`, and `/app/static`. The worker runs independently. Schedule encrypted backups, billing reconciliation dry-runs, overdue/reminder jobs and restore rehearsals externally; single-instance in-process scheduling is not a production scheduler.
6. Smoke-test login, tenant denial, consultation secret non-leak/join windows, billing generation/allocation/refund/reconciliation, uploads, audit events and cancellation/rescheduling.
7. Monitor structured container logs, readiness, 5xx/latency, worker failures, storage, Mongo replication/backup age and reconciliation drift. Never log request bodies, authorization headers, PHI, URLs or ciphertext.

Rollback: stop writes, preserve incident snapshots/log metadata, deploy the prior image digest, retain all encryption keys used by either version, restore the verified pre-migration backup only when forward repair is unsafe, then rerun smoke and reconciliation checks. Never roll back ciphertext while discarding its key.
