# Stabilization Phase 7 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- GitHub state: Not pushed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-7-profiles`
- Local implementation commit: `fdaeb14`
- Parent release: `feadd36`

## Objective

Deliver secure, branch-aware staff administration and a universal self-service profile and account-security workflow for every authenticated role.

## Delivered behavior

- Every authenticated role has a My Profile screen with allowlisted personal-field editing.
- Users cannot self-assign roles, permissions, branches, employment details or financial data.
- Password changes require the current password, enforce complexity, rate-limit failures, increment the token version and revoke existing sessions.
- Temporary-password accounts are restricted to the forced password-change workflow before accessing the workspace.
- Email changes require the current password and an expiring, single-use, rate-limited OTP.
- OTP values are HMAC-verified, encrypted in the outbound queue, never returned by the API and never included in audit descriptions.
- Verified email changes enforce normalized uniqueness, update linked doctor/patient snapshots and revoke existing sessions.
- Staff lifecycle is branch-membership scoped, preserving access and history in other branches.
- Clinic operators can view, edit, archive and restore staff within authorized organization branches.
- Staff branch assignments are organization-scoped and permission protected.
- Employment and financial fields are stored separately with encrypted sensitive values and masked by default.
- Privileged financial reveal operations are explicitly audited.
- Country-aware forms support Indian and international bank/tax fields.
- Employment documents accept validated PDF, PNG and JPEG files and support protected download and soft deletion.
- Staff and My Profile screens include accessible labels, pending states, disabled submissions and persistent load errors with Retry.

## Independent QA evidence

- Independent QA verdict: PASS.
- Focused Phase 7 acceptance: 5/5 passed.
- Full cumulative Phase 1-7 regression gate: 58/58 passed serially.
- Optimized frontend production build: passed (`main.1c033ccd.js`, `main.f40f51a3.css`).
- Backend compilation and `git diff --check`: passed.
- Local backend, frontend and MongoDB containers: healthy.

## QA corrections made before acceptance

- Corrected cookie-session authentication state initialization.
- Made staff lifecycle membership-scoped and prevented cross-organization assignment/reactivation.
- Hardened financial permissions, masking, reveal audit and encrypted storage.
- Added document signature/type validation and protected deletion.
- Made email uniqueness and OTP consumption safe against replay and competing claims.
- Corrected archive/restore status handling in the staff UI.
- Added accessible labels, operation progress and Retry behavior to My Profile.
- Corrected timezone-aware timestamp arithmetic in password throttling and email OTP expiry.
- Removed verification wording that could be mistaken for an OTP value in security response assertions.

## Deployment procedure

1. Back up MongoDB and verify the restore procedure.
2. Confirm the production field-encryption key set is available before backend startup.
3. Deploy the backend and verify readiness, authentication and profile index creation.
4. Smoke forced temporary-password login and confirm old tokens are rejected after password change.
5. Smoke email OTP request/confirm with the configured email provider and verify no OTP appears in API responses or logs.
6. Verify staff list/detail/edit/archive/restore in two branches of one organization and deny a foreign organization.
7. Verify masked financial reads, privileged reveal audit and country-aware form fields.
8. Upload, download and soft-delete one PDF and one image employment document.
9. Deploy the frontend and smoke My Profile and Staff Management for clinic admin, doctor, receptionist and patient roles.

## Monitoring

- Profile, password and email-change 4xx/5xx rates
- Password/OTP throttling and replay rejection rates
- Token-version and session-revocation failures
- Duplicate normalized-email claims
- Staff archive/restore and branch-assignment audit events
- Cross-organization staff access denials
- Financial reveal frequency and authorization failures
- Employment-document validation, storage and download failures
- Frontend profile/staff loading and retry events

## Rollback

- Restore code to Phase 6 documentation checkpoint `feadd36` (implementation `96bc7e5`).
- Preserve audit history and staff membership status changes for reconciliation.
- Do not delete encrypted staff-private records or employment documents during a code rollback.
- Existing token-version increments remain safe; affected users may need to sign in again.
- Restore the pre-deployment database only if schema/index verification or encrypted-data integrity fails.

## Deferred scope

- Production email/SMS delivery-provider expansion remains part of the provider/integration phase.
- Pharmacy/POS remains deferred.
- Production deployment requires a separate explicit instruction.
