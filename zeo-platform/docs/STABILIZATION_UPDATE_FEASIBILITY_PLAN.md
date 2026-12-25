# MediGenie Stabilization Update - Feasibility and Delivery Plan

**Decision baseline:** 2026-08-14
**Status:** Requirements clarified; implementation not started
**Priority:** Stabilize and extend the existing clinic system before Pharmacy/POS

## 1. Confirmed product rules

### Clinic administration

- Only Super Admin can create, manage, deactivate or otherwise control clinic-admin accounts.
- Clinic admins manage the operational users and records inside their assigned clinic organization and branches.
- Clinic admins cannot modify Super Admin settings or platform role templates.
- Clinic-specific roles and permissions remain branch/organization scoped and audited.

### Encounters

- Receptionists may view encounters but may not edit clinical content.
- Doctors and authorized clinic admins may edit open encounters.
- Completed encounters remain immutable; corrections use signed append-only amendments.
- Encounter creation, field changes, prescriptions, follow-ups, status changes and amendments must appear in an attributable Activity Log.

### Treatment chains and follow-ups

- At a return encounter, the doctor chooses either Continue existing treatment chain or Start new treatment chain.
- A booked follow-up suggests its linked chain, but the doctor makes the final choice.
- Creating a follow-up sets a target date and places it in the follow-up calendar/list; it does not reserve a slot.
- Doctor/receptionist contacts the patient and marks the follow-up confirmed only after agreement.
- Confirmation requires selecting a real available slot and creates a linked appointment.

### Services and categories

- Service categories support create, view, edit and archive.
- Archiving a category moves its active services to Uncategorized while retaining historical category snapshots.
- Category management is available directly from Add/Edit Service.
- Service duration must reserve a continuous available period across every booking channel.

### Staff and doctor lifecycle

- Doctors and staff are archived/deactivated, never hard-deleted.
- Historical assignments, appointments, encounters, invoices and audit records are preserved.
- Staff profiles include personal, employment and financial details.
- Financial fields: account holder, account number, bank, branch, IFSC, SWIFT, IBAN, PAN/tax ID and salary.
- Employment fields: start date, end date and employment documents.
- Sensitive values must be encrypted at rest, masked by default, permission-controlled and access-audited.
- Country-specific forms show relevant local and international bank fields without discarding the underlying global model.

### Billing and reporting

- Doctors and receptionists may create/finalize clinic invoices and record payments when permitted.
- Initial online provider is Razorpay; offline payment modes remain supported.
- India is the default invoice jurisdiction with configurable global fields.
- Indian invoices support clinic registration, GSTIN, SAC/HSN where applicable, CGST/SGST/IGST, invoice numbering, patient/customer details, amounts, balance, payment method and clinic logo. Digital signature is not required.
- Reports show invoiced revenue and actual collections separately, with doctor, service, category, branch, payment method and period breakdowns.

### Universal user profile

- Every logged-in user receives a My Profile and security area.
- Users can edit permitted personal information.
- Email changes require OTP verification.
- Password changes require the current password and appropriate session-security controls.
- Roles, permissions, branch assignments and employment controls cannot be self-modified.

### Internal assistant

- The assistant is an internal, role-aware operational assistant grounded in authorized clinic data.
- It may answer reporting/help questions, check doctor and service availability and create appointments.
- It does not create invoices in the first release.
- It must show the proposed patient, branch, doctor, service, date, time and mode and require explicit user confirmation before creating an appointment.
- It must use the same branch, permission, availability, duplicate and audit controls as the standard appointment interface.
- It must not provide autonomous medical advice or modify encounters, prescriptions, permissions or financial records.

### Body chart

- Provide separate male and female anterior/posterior clinical illustrations.
- Figures must show clear body regions, hands, feet and limbs without visible genitals.
- Existing annotations require coordinate migration and regression testing.

## 2. Organization and branch architecture

- A clinic organization may contain one or multiple branches.
- Subscription plans define the number of active branches permitted.
- Each branch has its own IANA timezone, identity/contact settings, schedules, appointments, invoices, services/pricing and operational reporting context.
- All appointment timestamps are stored in UTC; schedules and patient-facing slots are interpreted and displayed using the appointment branch timezone.
- Device/browser timezone never changes the authoritative branch schedule.
- Doctors and staff receive explicit memberships for one or more branches.
- Receptionists see only assigned branches.
- A multi-branch doctor receives a combined calendar and must never be double-booked across branches.
- Availability periods are branch-specific and include sufficient collision and optional travel/buffer validation.
- Patients have an organization-wide identity and consolidated clinical history.
- Authorized doctors can view records across the organization's branches.
- Every appointment, encounter, prescription, follow-up, document and invoice visibly identifies its originating branch.
- Cross-branch clinical access is audited; cross-organization access remains forbidden.

## 3. Delivery phases

### Phase 1 - Baseline onboarding and authority

- Reproduce registration through first appointment from a clean clinic application.
- Correct doctor creation, schedule persistence, setup checklist targets and completion state.
- Apply the confirmed clinic-admin authority model.
- Establish deterministic onboarding acceptance tests.

### Phase 2 - Organization, branches and plan entitlements

- Organization/branch schema and legacy single-clinic migration.
- Plan-based active-branch limits.
- Branch memberships, branch selector and current-context APIs.
- Organization-wide patient identity with branch-tagged records.
- Cross-branch and cross-organization authorization tests.

### Phase 3 - Multi-period, multi-branch availability

- Multiple availability periods per weekday and branch.
- Leaves, blocks and optional travel/buffer intervals.
- Service-duration continuity and collision rules.
- Unified availability API for every booking surface.
- UTC storage and branch-timezone boundary testing.

### Phase 4 - Booking, rescheduling and follow-up confirmation

- Slot-based rescheduling for clinic admin, receptionist, doctor and patient.
- Inline patient search/create with duplicate warnings.
- Target-date follow-ups, contact status and confirmation workflow.
- Confirmed follow-up appointment creation and chain linkage.

### Phase 5 - Encounters and treatment chains

- Open encounter edit permissions and completed-record amendments.
- Complete human-readable encounter Activity Log.
- Explicit continue-chain/start-chain decision.
- Branch-labeled longitudinal chain timeline.
- Doctor, patient, receptionist and clinic-admin role-play QA.

### Phase 6 - Services, categories and online consultation refinement

- Complete category CRUD/archive and Uncategorized migration.
- In-form category management.
- Branch service/pricing assignments and duration verification.
- Online/hybrid link, email and lifecycle verification.

### Phase 7 - Staff and universal user profiles

- Detailed doctor/staff view, edit and archive workflows.
- Encrypted and masked financial/employment fields and protected documents.
- Branch assignments.
- My Profile, password changes and email OTP verification.

### Phase 8 - Clinic invoicing and Razorpay

- Encounter-to-invoice workflow with additional services/items.
- GST-ready, globally configurable clinic/branch templates.
- Doctor/receptionist issue and collection flows.
- Razorpay and offline payments, receipts, balances, refunds and audits.

### Phase 9 - Advanced clinic reporting

- Invoiced versus collected revenue.
- Doctor/service/category/branch/payment/period analysis.
- Appointment, utilization, patient, follow-up and treatment-chain KPIs.
- Comparisons, charts and exports with reconciliation tests.

### Phase 10 - Integrations and internal assistant

- SMTP/email and Razorpay credentials, SDK and webhook verification.
- Deterministic read/report/availability intents.
- Confirmed appointment creation through the assistant.
- Permission, branch, privacy, concurrency and audit tests.

### Phase 11 - Medication knowledge base and body chart

- Clinic medication catalog, aliases and confirmed autocomplete learning.
- Preserve compatibility with future location-based pharmacy inventory.
- Male/female anterior/posterior artwork and annotation migration.

## 4. Delivery controls

- Implement one frozen module/phase at a time.
- Run focused developer tests, independent QA and relevant cumulative regressions before acceptance.
- Do not deploy a phase with an unresolved blocker.
- Take recoverable production backups before database migrations or deployment.
- Verify production health, tenant isolation, role boundaries and audit evidence after deployment.
- Update the module completion log and handoff records after every accepted phase.
- Pharmacy/POS is excluded from this stabilization program by product decision; a separate solution will be used.

## 5. Feasibility conclusion

All requested stabilization updates are feasible. Multi-branch support is the principal architectural dependency and must precede schedule, reporting, staff, billing and future inventory work. The assistant's appointment-creation capability is feasible when implemented as a confirmed, permission-controlled workflow using the same authoritative availability and booking APIs as the normal interface.
