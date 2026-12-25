# Review fixes and acceptance — 8 September 2026

## Changes

- Patient-visible documents from every clinic identity linked to the signed-in patient now use the same scope for listing and downloading. Other users' documents, internal/clinical documents, deleted documents, archived patient identities and staff cross-branch downloads remain denied.
- The Patient 360 next-appointment query selects Scheduled/Confirmed bookings, including legacy case variants, rather than retaining future Rescheduled and other terminal records.
- Declared pytest, xdist, asyncio and httpx test dependencies with explicit versions; set the async fixture loop scope.
- Repaired scheduling fixtures to include booking locks, visits and asynchronous cursors, and provide valid patient/doctor records before asserting confirmation validation.
- Updated an invoice unit fixture for linked identity reads. Updated older financial acceptance tests to issue drafts before collecting payment, and the clinical acceptance test to respect the current patient body-chart privacy rule.
- Added HTTP document-download regressions, linked identity/terminal-status regressions, real MongoDB booking race/recovery tests, and a repeatable acceptance runner.

At the time this acceptance ran, the changes were local and the isolated test databases contained no production records. The reviewed patient-module fix was later deployed; commit and publication status is recorded in the release-readiness audit.

## Verification

| Check | Result |
| --- | --- |
| Expanded backend acceptance | **165 passed**: 162 mutation/unit checks, then 3 totals checks |
| Frontend | **14 suites, 46 tests passed** |
| Optimized frontend build | Successful |
| Real MongoDB races | Same doctor, same patient across doctors, cross-branch doctor conflicts: exactly one successful competing booking; independent bookings all succeed |
| Recovery | Insert failure releases locks; stale lock fails closed and explicitly reviewed synthetic recovery succeeds; competing check-in/cancellation rolls back replacement rescheduling |
| Mixed HTTP traffic | **240/240 HTTP 200**, including 24 synthetic invoice-draft writes, concurrency 8, 6.83 seconds, p95 433.70 ms, maximum 469.61 ms |
| Backup/restore | **247 documents restored, zero failed**, 50 collections, 18 users; invoice unique indexes retained |
| Diff whitespace check | Passed |

The backend gate covers availability, booking, clinical completion/amendments and audit boundaries, invoice issue/collection/refunds and concurrency, reports, session expiry, document/body-chart privacy, medication behavior, provider contracts and Patient 360 counts. Provider calls tested through mocks or unconfigured behavior are not real settlement/delivery evidence.

One exploratory combined run exposed a test ordering race: a totals test fetched a temporary patient just before another module cleaned it up. The final runner executes totals after mutation fixtures finish, retaining the configured two workers/loadscope policy. The final sequence passes without relaxing an assertion or weakening application protections.

## Reproduction

`backend/tests/run_review_acceptance.py` requires `REVIEW_ACCEPTANCE_DISPOSABLE=1`, a `DB_NAME` beginning `medigenie_review_`, and explicit `MONGO_URL`, `REACT_APP_BACKEND_URL`, `TEST_USER_PASSWORD`. Run it only against a disposable seeded app/database with the declared test dependencies installed. It enables the separate MongoDB race tests and writes JUnit XML under `backend/test-results/review`.

Execution evidence is retained in the local backend container at `/tmp/medigenie_gate_8dlgyalz/test-results/review/`. Test tool dependencies are in `/tmp/medigenie-review-tools`, leaving the existing app environment unchanged. Disposable app and database containers are `medigenie-review-api-20260907` and `medigenie-review-mongo-20260907`; source was copied into the test app, not mounted for live edits. The review backup is `/tmp/medigenie-review.archive` in the disposable MongoDB container, restored into `medigenie_review_restored_20260908`.

## Remaining acceptance limits

- **Real providers:** Razorpay settlement/refund and signed delivery from the provider, actual email/SMS/WhatsApp delivery, Google OAuth/calendar and online consultation provider acceptance still require configured test credentials and designated test recipients/accounts. No live provider transaction or outbound message was attempted. No current production configuration claim is made.
- **Browser/responsive/keyboard:** The local login page rendered during the initial attempt, but the resumed browser session encountered an attachment timeout, a stopped frontend server, and then a URL-policy block on its generated error page. The frontend server was restarted; no policy bypass or alternate browser workaround was attempted. Full role journeys, phone/tablet layouts, keyboard navigation and browser document download acceptance remain incomplete.
- **Load:** This was a short, bounded local mixed workload, not a sustained production capacity or soak test.
- **Disaster recovery:** The drill restores a synthetic MongoDB archive and indexes. It does not certify restoration of production patient files, encryption keys, all deployment settings or a production recovery-time objective.
- **Historical suites:** The selected current gate is green; the entire historical backend directory was not certified. Older suites have independent fixture/credential assumptions documented in previous audits.

## Booking-lock recovery procedure

Locks deliberately do not expire automatically. Before removing a stale lock, stop or conclusively identify the owning worker as stopped, inspect relevant doctor/patient appointments and any reschedule claim/replacement, resolve incomplete writes, then remove only the reviewed lock and retry booking. Never delete an old-looking lock while a writer could still commit. The acceptance test exercises a known-abandoned synthetic lock; operational owner attribution and full crash-injection drills remain further work.
