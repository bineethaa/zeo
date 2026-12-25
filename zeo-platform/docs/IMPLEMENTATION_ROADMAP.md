# MediGenie Implementation Roadmap

Last updated: 2026-08-13

## Delivery rule

Work proceeds one phase at a time. A phase is complete only when its implementation, independent QA, regression tests, documentation, and local Docker verification pass. The next phase must not begin before the current phase is marked Complete in `MODULE_COMPLETION_LOG.md`.

## Phase sequence

1. Permission and navigation synchronization
2. Clinic Admin operational completeness
3. Onboarding guide and schedule/timezone correctness
4. Multi-clinic membership and Super Admin global Patient 360
5. Clinic application approval and activation
6. Platform billing and recurring invoicing
7. Super Admin dashboard redesign
8. Online consultations
9. Server deployment and production verification
10. Pharmacy and POS (deferred feature release after deployment)

## Phase 1 - Permission and navigation synchronization

Objective: make effective permissions the single source of truth across navigation, route guards, page actions, APIs, exports, and dashboards.

Scope:

- Support cloned and custom clinic roles.
- Display Encounters when `encounters.view` is granted.
- Remove static navigation and inappropriate direct-role assumptions.
- Refresh effective permissions after role changes.
- Preserve clinic isolation and platform-only capabilities.
- Add positive and negative permission tests.

Acceptance gate:

- A custom Clinic Admin Add-on role sees only permitted modules.
- Encounter list/detail access matches `encounters.view`.
- Removing a permission removes UI and API access after refresh.
- Direct URL access cannot bypass permissions.
- Cross-clinic access remains denied.

## Phase 2 - Clinic Admin operational completeness

- Add a complete clinic encounter list and detail workflow.
- Add a clear Clinic Admin appointment-creation workflow.
- Connect dashboard encounter metrics to actionable lists.
- Define and enforce encounter read/edit/amend permissions.
- Verify doctor creation and working-hour persistence.

## Phase 3 - Onboarding and scheduling

- Link checklist steps to exact edit/create screens.
- Keep completed steps reviewable.
- Show checklist loading and failure states.
- Add explicit clinic timezone configuration and schedule preview.
- Verify public slots against configured clinic/doctor timezones.

## Phase 4 - Multi-clinic identity and global Patient 360

- Introduce user-to-clinic memberships with clinic-specific roles.
- Migrate existing single-clinic relationships safely.
- Add clinic columns and clinic filters to Platform Users.
- Build cross-clinic Super Admin Patient 360.
- Keep all clinic-user views restricted to their clinic.

## Phase 5 - Clinic approval and activation

- Change registration into an application workflow.
- Add review, request-information, approval, rejection, payment-pending, and activation states.
- Add Super Admin notifications and an approval inbox.
- Issue secure activation invitations only after approval.

## Phase 6 - Platform billing

- Add initial clinic payment recording and approval.
- Separate subscription, setup, maintenance, consultation, add-on, credit, and adjustment invoices.
- Add monthly/yearly recurring schedules and idempotent invoice generation.
- Add payment allocation, proof/reference, reminders, refunds, and overdue handling.

## Phase 7 - Super Admin dashboard

- Focus primary metrics on revenue, clinics, patients, users, receptionists, AI usage, and appointments.
- Replace redundant charts with one meaningful selectable trend view.
- Add date-range and previous-period comparison controls.
- Retain a compact renewals/subscription risk panel.

## Phase 8 - Online consultations

- Add in-person, online, and hybrid service modes.
- Add provider-independent meeting-link handling.
- Control link visibility by role, patient ownership, and appointment time window.
- Add share/join actions, reminders, and audit events.
- Keep provider integrations modular.

## Phase 9 - Server deployment

- Create a release branch and deployment checklist.
- Back up and migrate the database.
- Configure production secrets, domains, TLS, storage, workers, monitoring, and backups.
- Run smoke, security, tenant-isolation, billing, upload, and rollback tests.
- Obtain deployment sign-off before beginning Pharmacy/POS.

## Phase 10 - Pharmacy and POS

Deferred until Phase 9 is complete. Planned sub-releases: product/formulary master; locations, suppliers, purchases, batches and expiry; prescription reservation/dispensing; pharmacist role; POS and payments; reports and reconciliation; import tools.

## Completion standard

Every phase requires:

- Implementer self-test
- Independent QA review
- Focused automated tests
- Relevant regression suite
- Frontend production build
- Backend syntax/startup verification
- Local Docker health check
- Security and tenant-isolation checks
- Documentation and completion-log update
- No unresolved release-blocking defect in phase scope
