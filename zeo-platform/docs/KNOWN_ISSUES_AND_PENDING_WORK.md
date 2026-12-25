# Known Issues and Pending Work

## Known Issues
1. **Infrastructure CORS Issue (Low Priority)**
   - *Description*: K8s Ingress occasionally overrides FastAPI CORS rules.
   - *Status*: Blocked pending infrastructure configuration. Does not break core app logic if routed through the same domain.
2. **React Hook Dependencies (Low Priority)**
   - *Description*: ~93 warnings in the console regarding missing dependencies in `useEffect`/`useCallback`.
   - *Status*: Technical debt. No functional impact. Explicitly deferred by the user on 2026-07-03 in favor of higher-value features — still pending whenever prioritized.
3. **Backend test suite aggregate rate-limit fragility (Low Priority, test infra only)**
   - *Description*: Running the entire ~30-file legacy `tests/` folder in a single `pytest` invocation can occasionally trip the production login rate limiter (`rate_limit.py`, 10 attempts/60s/IP) on a cold cache, because several files each log into many seeded accounts in tight loops. Mitigated on 2026-07-03 via a login-response cache in `tests/conftest.py`, which handles the common case (a few files run together) but not a guaranteed cold-start of the full historical suite in one shot.
   - *Status*: Documented backlog item, not fixed. Would require either a dedicated test-only JWT-minting bypass or deliberately staggering login calls suite-wide (both out of scope for the bug that prompted this investigation). The production rate limiter itself was intentionally left unmodified — do not weaken it to make tests pass.

## Resolved This Session (2026-07-02 → 2026-07-03) — see `CHANGELOG.md` for full detail
- ~~Calendar Async Sync Queue~~ → Done: `calendar_sync_worker.py` (fire-and-forget + exponential-backoff retry sweep).
- ~~Super Admin Webhook Dashboard~~ → Done: `/super-admin/webhooks` (view + replay failed events).
- ~~Dynamic iCal subscription URLs per doctor~~ → Done: `/api/public/calendar/{doctor_id}/{token}.ics`.
- ~~Clinic Admin subscription self-upgrade~~ → Done: `/clinic-admin/subscription` (also fixed a tenant-isolation gap in the underlying endpoints — they had no clinic-ownership check at all before this).
- ~~System roles could only be viewed/cloned, not edited~~ → Done: tenant-safe clinic-override editing for all system roles except Super Admin.
- ~~Website CMS had no content editing / FAQ-Testimonial edit-delete / SEO fields were fake-disabled~~ → Done: full CRUD + content editing + Gallery.
- ~~2 failing pytest files blocking Codex handover~~ → Done: `test_iter32_website_cms.py` (xdist race) and `test_iter33_appointment_regression_webhook_replay.py` (missing env-var default) both root-caused and fixed; verified via testing_agent (iteration_34).
- ~~RBAC lockout when a user's `user_roles` rows all point to a deleted role~~ → Done: `get_effective_permissions()` now falls back to slug-based resolution instead of silently returning zero permissions.

## Pending Work (Future Scope)
1. **Frontend Payment Gateway Integration (High Priority)**
   - *Description*: The backend has real integrations for Stripe/Razorpay (including subscription payment create-order/verify), but no frontend "Checkout" UI is wired up yet for either appointment payments or plan-upgrade payments.
2. **React Hook Dependency Cleanup (Low Priority)**
   - *Description*: See Known Issues #2.
3. **Advanced Calendar Features (Medium Priority)**
   - *Description*: QuickBookModal via drag/drop on the calendar UI.
4. **AI Analytics Dashboard (Low Priority)**
   - *Description*: UI to monitor token usage and costs across clinics.
5. **Webhook Replay Dashboard Enhancements (Low Priority)**
   - *Description*: Bulk replay, date-range filtering, and export.
6. **Custom Domain for Clinic Websites (Low Priority)**
   - *Description*: Explicitly out of scope in the session that built the Website CMS revamp — clinics currently use a `/clinic/{slug}` path, not a custom domain.