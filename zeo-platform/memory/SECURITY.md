# MediGenie Security Hardening Notes

## Iteration 3.5 — Security audit fixes applied (Feb 27, 2026)

| # | Severity | Issue | Fix | Status |
|---|----------|-------|-----|--------|
| SEC-001 | CRITICAL | JWT_SECRET had a hardcoded dev fallback enabling token forgery | `auth.py` fails fast at import if env var missing or matches the dev fallback. Strong random secret in `.env`. | ✅ Fixed in code |
| SEC-002 | HIGH | CORS wildcard `*` reflected every origin | `server.py` now reads explicit allowlist from `CORS_ORIGINS` env. **However** the K8s ingress in this preview environment overrides FastAPI's response with `Access-Control-Allow-Origin: *`. See infra note below. | ✅ Fixed at app layer · ⚠️ Needs ingress fix at deploy time |
| SEC-003 | HIGH | `PATCH /api/appointments/{id}/status` had no role/tenant check | Added role gate (patients refused, doctors only own appointments) and tenant isolation | ✅ Fixed |
| SEC-004 | MEDIUM | All auto-provisioned accounts got `password123` | `auth.generate_temp_password()` returns a 14-char random token; `UserInput.password` default is now `None`; assistant + RBAC user-create flows surface the temp password once and set `must_change_password=True` | ✅ Fixed |
| SEC-005 | MEDIUM | CSV formula injection via `=`, `+`, `-`, `@`, `\t`, `\r` cell prefixes | `export_routes._safe_cell` prefixes triggers with `'` (also strips leading whitespace before checking) | ✅ Fixed |
| P3 | LOW | No rate limiting + Mongo regex injection on search | New `rate_limit.py` middleware (per-IP, per-endpoint TTL bucket); `re.escape` applied to all user-supplied regex search inputs | ✅ Fixed |

## Required production environment variables

```
JWT_SECRET=<openssl rand -hex 64>           # MANDATORY — boot fails without it
CORS_ORIGINS=https://app.medigenie.in,...    # MANDATORY — comma-separated, no wildcards
MONGO_URL=mongodb://...                      # MANDATORY
DB_NAME=medigenie                            # MANDATORY
EMERGENT_LLM_KEY=sk-emergent-...             # MANDATORY for AI assistant
```

## ⚠️ Infrastructure-level item — CORS override at ingress

The MediGenie preview/production deployment runs FastAPI behind a Kubernetes ingress that injects:
```
access-control-allow-origin: *
access-control-allow-headers: *
```
on every preflight, **regardless** of what FastAPI returned. This means SEC-002 is effective at the FastAPI layer (verified on `localhost:8001` — evil origins are rejected) but **not** at the public URL.

### Practical risk assessment
- The ingress does **not** set `Access-Control-Allow-Credentials: true`, so cookie-based CSRF via browser CORS is still blocked.
- Bearer tokens are stored in `localStorage` and are protected by the browser's same-origin policy — an attacker page on `https://evil.com` cannot read MediGenie's localStorage.
- The residual risk is: any host that has a stolen Bearer token (via phishing, XSS, or shoulder-surfing) can call the API from any origin. The CORS allowlist would have been a defense-in-depth layer against this.

### What to do at production deploy time
Choose ONE:
1. **Remove the CORS handler from the ingress entirely.** Let FastAPI own CORS end-to-end. This is the cleanest fix.
2. Mirror the same allowlist at the ingress (e.g. NGINX `add_header Access-Control-Allow-Origin $http_origin always;` only when `$http_origin` matches the allowlist).

## Out-of-scope follow-ups (P2)
- Force password reset UI on first login (the `must_change_password` flag is now set, no enforcement yet)
- Switch rate-limit storage from in-memory dict to Redis for multi-replica deployments
- Add `decode_jwt` failure logging at DEBUG level (not the token, just the exception class)
- Extract the appointment status auth pattern into a reusable dependency for encounter/billing mutation endpoints

## Addendum — Correction + test-infra note (Jul 3, 2026)
- **Correction**: the "Practical risk assessment" note above (line 35) says Bearer tokens are stored in `localStorage` — that was true at the time of the Feb 27 audit but is now **outdated**. A later hardening pass (testing_agent iteration_21, `docs/CHANGELOG.md`) migrated token storage to `sessionStorage` across login/register/OAuth-callback/API-interceptor/logout specifically to reduce XSS persistence risk. Treat `sessionStorage` as current/authoritative; this file is kept as a historical audit record and intentionally not rewritten in place.
- The P3 rate-limit item above (`rate_limit.py`, 10 login attempts/60s/IP) is still active and untouched. While stabilizing the backend pytest suite for the Codex handover (Jul 3), this limiter was found to collide with the *test suite's own* aggregate login volume across ~27 files (unrelated to any real security concern) — mitigated on the test-client side only via a login-response cache in `backend/tests/conftest.py`. See `docs/CHANGELOG.md` "Session N+3" and `docs/KNOWN_ISSUES_AND_PENDING_WORK.md` for detail. The production rate limiter itself was deliberately left unmodified.
