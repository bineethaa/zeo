# Database Documentation

## Database Type
- **MongoDB** (NoSQL Document Store), accessed asynchronously via Motor.

## Core Collections
1. **users**: Platform and clinic users. Fields: `user_id`, `email`, `password_hash`, `role`, `clinic_id`, `status`.
2. **clinics**: Tenant profiles. Fields: `clinic_id`, `name`, `slug`, `plan_id`, `status`.
3. **patients**: End-users treated at clinics. Fields: `patient_id`, `clinic_id`, `name`, `phone`, `date_of_birth`.
4. **doctors**: Clinical staff profiles linked to users. Fields: `doctor_id`, `clinic_id`, `user_id`, `specialization`.
5. **appointments**: Scheduling records. Fields: `appointment_id`, `clinic_id`, `patient_id`, `doctor_id`, `appointment_datetime`, `status`, `invoice_id`.
6. **encounters**: Clinical visits. Fields: `encounter_id`, `appointment_id`, `status`, `chief_complaint`, `diagnosis`, `started_at`, `closed_at`.
7. **treatment_chains**: Groupings of encounters for ongoing issues.
8. **prescriptions**: Medication orders linked to an encounter.
9. **invoices**: Billing records detailing line items, subtotal, discount, tax, total, and balance.
10. **payments**: Transactions paying off invoices.
11. **integration_settings**: Securely stores encrypted API keys for Stripe, Resend, Twilio, etc.
12. **audit_logs**: Immutable ledger of system events.
13. **clinic_websites**: Settings for public dynamic websites. Fields: `website_id`, `clinic_id`, `is_enabled`, `mode`, `theme_preset`, `primary_color`.
14. **clinic_website_pages**: Website CMS pages. Fields: `page_id`, `clinic_id`, `page_key`, `title`, `is_enabled`.
15. **clinic_website_faqs**: Public FAQ items. Fields: `faq_id`, `clinic_id`, `question`, `answer`.
16. **clinic_website_testimonials**: Public testimonials. Fields: `testimonial_id`, `clinic_id`, `patient_display_name`, `rating`, `comment`.
17. **clinic_website_gallery** *(added 2026-07-02)*: Clinic photo gallery shown on the public website. Fields: `image_id`, `clinic_id`, `image_path` (relative `/static/...` path, local disk storage), `caption`, `is_enabled`, `display_order`.
18. **roles**: RBAC role definitions (system + custom + clinic overrides). Fields: `role_id`, `clinic_id` (null for global system templates), `slug`, `name`, `permissions` (list of slugs), `is_system_role`, `permissions_customized` *(added 2026-07-02 — true once a Super Admin manually edits a global template, prevents `seed_rbac.py` from overwriting it on reseed)*, `overrides_global_role_id` *(added 2026-07-02 — set on clinic-specific override rows, points back to the source global template)*.
19. **calendar_sync_jobs** *(added 2026-07-03)*: Async retry queue for Google Calendar sync. Fields: `job_id`, `appointment_id`, `action` (create/update/cancel), `status` (pending/success/failed/exhausted/skipped), `attempts`, `max_attempts`, `last_error`, `next_retry_at`.

## Field additions to existing collections (2026-07-03)
- **doctors.ical_token**: lazily-generated random hex token gating the doctor's public, unauthenticated `.ics` calendar subscription feed. Rotatable via a "Regenerate" action (invalidates any previously-subscribed calendar app).
- **plans.visibility**: pre-existing field (`"public"` / `"private"`), now actively consumed by `GET /api/subscriptions/plans` to hide internal/sales-assisted tiers (e.g. "Legacy", "Enterprise") from the Clinic Admin self-upgrade catalog.

## Data Isolation
- Almost all collections (except `users` for super admins, `clinics`, `plans`) require a `clinic_id` field. Database queries must always filter by this field to enforce tenant isolation.

## Schema Enforcement
- Handled at the application layer via Pydantic models (`/app/backend/models.py`). MongoDB itself operates schemaless, but the API rejects invalid data before insertion.

## Seeding
- Scripts provided in `/app/backend/`:
  - `seed_plans.py`: Initializes SaaS pricing plans.
  - `seed_rbac.py`: Sets up default roles.
  - `seed_manual_testing_env.py`: Generates complete dummy datasets (clinics, users, patients, encounters) for testing.