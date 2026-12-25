# MediGenie Doctor, Reception and Visit Billing Master Plan

**Prepared:** 2026-08-28
**Status:** Authoritative master product and implementation plan; implementation in progress
**Supersedes for execution:** `docs/DOCTOR_WORKSPACE_REDESIGN_PLAN.md` while preserving it as the original Doctor-planning record
**Direction:** Design one shared visit lifecycle that supports clinics with reception and doctor-only clinics

## Master-plan scope

This document incorporates the complete original Doctor Workspace plan and extends it with Reception, Clinic Admin participation, shared visit/queue behavior and rebuilt service/product invoicing.

The master plan therefore includes all original Doctor requirements:

- Walk-in encounters without appointments.
- Online and staff-booked appointment check-in.
- Doctor and receptionist collaboration.
- New problem versus existing treatment-chain selection.
- Clinical-first Patient 360.
- Live waiting queue.
- Direct patient search and quick-start encounter.
- Redesigned consultation workspace.
- Follow-up continuity.
- Permissions, auditability and duplicate prevention.
- The original eight Doctor implementation phases.
- The original 14 Doctor acceptance journeys.

Where this master plan and the earlier Doctor document differ, this master plan is authoritative because it coordinates all roles against one visit and billing contract.

## Implementation progress — 2026-08-29

The first shared-workflow slice is implemented locally:

- Shared Visit persistence, queue numbering and branch/doctor scoping.
- Idempotent appointment check-in linked to one waiting encounter and one Visit.
- Walk-in registration for receptionist-managed and doctor-only clinics.
- Doctor/Reception Today APIs with scheduled appointments and live visit states.
- Reusable Today workspace on both dashboards with check-in and walk-in actions.
- Doctor encounter start/resume with explicit existing-chain versus new-chain selection.
- Legacy appointment check-in remains compatible and now synchronizes the shared Visit.
- Consultation now captures the required chief complaint, symptoms/history and diagnosis fields.
- Completing an encounter advances the shared Visit to Clinical complete.
- Doctor ownership is enforced on encounter start/update, and Reception receives an operationally redacted encounter view.
- Patient 360 prescription rendering, clinic-scoped statistics, legacy patient IDs and vital-entry scope were stabilized.

This is the foundation of Master Phases 1–3, not completion of those phases. Patient 360, consultation workspace replacement, follow-up conversion, visit-aware invoicing, clinical-complete handoff and the complete acceptance suite remain pending.

## 1. Product objective

Rebuild the Doctor and Reception workspaces around the patient's visit rather than around disconnected modules. The system must work equally well when:

1. A receptionist manages booking, arrival, queue, follow-ups and payment before or after the doctor handles the clinical encounter.
2. A doctor operates alone and performs the permitted front-desk actions without needing a receptionist account.

The redesign must also replace the current invoice-entry experience with a structured workspace that can bill for:

- Services rendered during a visit.
- Non-pharmacy products supplied or sold by the clinic.
- Approved manual/custom invoice items when the user has permission.

Pharmacy/POS and medicine inventory remain outside this program. A general clinic product can be invoiced, but stock purchasing, batches, expiry, dispensing and pharmacy workflows must not be introduced under this redesign.

## 2. Core design principle: one visit, multiple roles

Introduce a consistent **Visit** concept in the UI and API contract. A visit represents the patient's arrival and progress through the clinic. It can originate from:

- An online appointment.
- A staff-booked appointment.
- A converted follow-up.
- A walk-in.
- A direct doctor-started encounter.

A visit connects the operational and clinical records without collapsing their responsibilities:

- Appointment: reservation of doctor/service/time.
- Follow-up: continuity task and intended return.
- Visit/queue record: what is happening at the clinic today.
- Encounter: protected clinical record.
- Invoice: commercial record of services/products rendered or supplied.

The system should link these records explicitly while retaining their separate audit, lifecycle and permission rules.

## 3. Supported clinic operating models

### Model A — Clinic with reception

Reception can:

- Search or register a patient.
- Book and reschedule appointments.
- Create and manage follow-ups within permission.
- Convert a follow-up to an appointment.
- Mark a booked patient checked in.
- Register a walk-in and place the patient in the correct doctor's queue.
- Assign or reassign the visit before consultation, subject to rules.
- View queue/encounter progress without accessing protected clinical content.
- Prepare an invoice from services/products.
- Collect payments, issue receipts and manage permitted refunds/cancellations.

Doctor can:

- See checked-in and assigned patients immediately.
- Review a clinical patient snapshot.
- Start or resume the encounter.
- Select a new treatment chain or continue an existing chain.
- Complete clinical documentation and follow-up plan.
- Add or confirm services/procedures rendered.
- Review, issue or collect an invoice only when granted billing permissions.

### Model B — Doctor-only clinic

The Doctor Today workspace exposes the same essential arrival actions in a compact form:

- Search/create patient.
- Check in an existing appointment.
- Register walk-in.
- Add the patient to the doctor's queue.
- Start/resume encounter.
- Schedule follow-up or appointment.
- Build and settle the invoice if permitted.

The doctor must not switch into a simulated Reception portal. Shared components and APIs should appear naturally inside the Doctor workspace according to permissions and clinic configuration.

### Model C — Mixed or flexible operation

- Reception may check in the patient, but the doctor can correct or complete arrival if reception is unavailable.
- A doctor may register an urgent walk-in directly.
- Reception may finish billing after the doctor completes clinical work.
- Doctor may collect immediately when reception is closed and billing permission is enabled.
- Every transition records the acting user and role.

### Model D — Clinic Admin participating in operations

- Clinic Admin may open the same Front Desk, appointments, follow-ups and billing workspaces when granted the corresponding operational permissions.
- Clinic Admin can check in patients, register walk-ins, create/convert follow-ups and prepare invoices through the same shared components used by Reception.
- Admin access must not create a separate appointment, follow-up or billing implementation with different rules.
- Configuration and oversight remain available in the Admin area, while day-to-day operational actions follow the shared Visit lifecycle.

## 4. Shared visit lifecycle

### States

Use a clear operational state machine:

1. **Scheduled** — appointment exists; patient has not arrived.
2. **Checked in** — arrival confirmed.
3. **Waiting** — ready in a doctor's/room's queue.
4. **In consultation** — an encounter has started.
5. **Clinical complete** — encounter completed; billing/follow-up may still need action.
6. **Visit complete** — required operational work is done.

Alternative terminal states:

- No-show.
- Cancelled.
- Left before consultation.

### Rules

- Check-in may be performed by reception or an authorized doctor.
- Check-in must never create a second appointment or encounter.
- Starting an encounter moves the visit to In consultation atomically.
- If an open encounter already exists, the action is Resume encounter.
- Completing the encounter moves the visit to Clinical complete.
- Visit complete must not require full payment when the clinic allows credit/partial payment; the invoice can remain due.
- Reopening a completed clinical record is forbidden; use the amendment workflow.
- All state transitions are idempotent, tenant-safe and audited.

## 5. Reception workspace information architecture

Replace the current fragmented reception navigation with:

1. **Front Desk / Today** — arrivals, live queue and immediate actions.
2. **Appointments** — calendar/list, booking, rescheduling and no-shows.
3. **Patients** — search, registration and permitted Patient 360 view.
4. **Follow-ups** — due, overdue, upcoming, confirmed and converted.
5. **Billing** — invoice queue, drafts, outstanding balances, receipts and refunds.
6. **End of Day** — collections and reconciliation, subject to permission.

## 6. Reception “Front Desk / Today” workspace

### Persistent actions

- Global patient search.
- **Register walk-in**.
- **Book appointment**.
- **Create follow-up**.
- Branch selector.
- Date and current clinic status.

### Arrival list

Display today's expected patients with:

- Appointment time.
- Patient name, age/sex where permitted and patient ID.
- Doctor and service.
- Online/in-person mode.
- New/returning patient indicator.
- Follow-up/treatment-chain indicator without exposing clinical detail.
- Arrival/queue state.
- Actions: Check in, reschedule, cancel/no-show, view permitted patient summary.

### Live queue

Group or filter by doctor and optionally room. Show:

- Queue token/order.
- Arrival time and waiting duration.
- Patient and doctor.
- Service or Walk-in.
- State: Waiting, In consultation, Clinical complete or Visit complete.
- Billing state: Not prepared, Draft, Issued, Part-paid or Paid.
- Action appropriate to state: Edit arrival, Prepare invoice, Collect payment, View receipt.

Reception must see encounter progress only—not clinical notes, diagnosis or prescriptions unless a separate permission explicitly allows a particular output such as a printable prescription.

## 7. Complete Doctor workspace design

The existing Doctor portal is replaceable. Preserve proven clinical rules and records, but do not preserve the current fragmented navigation or basic dashboard presentation.

### Doctor information architecture

Replace the current Doctor navigation with:

1. **Today** — live working dashboard and patient queue.
2. **Patients** — global search, recent patients, patient creation and Patient 360.
3. **Clinical Records** — open, draft and completed encounters. Treatment chains appear as clinical history and encounter context instead of a disconnected primary task.
4. **Follow-ups** — due, overdue, upcoming and contact/appointment state.
5. **Schedule** — appointments, availability and online consultations.
6. **Billing** — shown only with permission and clinic preference.
7. **My Profile & Settings** — doctor profile, signature, preferences and calendar subscription.

### Doctor Today dashboard

The Doctor Today page should answer:

1. Who is waiting for me now?
2. Which patient needs attention next?
3. Is this a new clinical problem or a continuation?
4. What work remains before the patient leaves?

Persistent actions:

- Global patient search.
- **Start walk-in encounter** primary action.
- **Add patient** secondary action.
- Branch selector where applicable.
- Current date, availability state and assistant access.

The live queue card shows:

- Queue number and arrival time.
- Patient name, age, sex and patient ID.
- Appointment time and service, or a Walk-in label.
- Visit reason when available.
- New or returning patient.
- Allergy and clinical-alert indicators.
- Waiting duration.
- Booked, Arrived, Waiting, In consultation or Completed state.
- View snapshot and Start/Resume encounter actions.

Work-requiring-attention sections include:

- Draft/open encounters.
- Overdue follow-ups.
- Results/documents awaiting review when implemented.
- Incomplete or unsigned clinical outputs when applicable.

Supporting sections include today's remaining appointments, recent patients, follow-ups due today/this week and compact daily totals. Analytics must not dominate the working screen.

### Doctor patient search and quick start

The doctor must not need to navigate through a patient-list page before starting care.

The quick-start drawer should:

1. Search by name, phone, email, patient ID and tags.
2. Display safe duplicate and branch-membership warnings.
3. Show a compact clinical preview.
4. Offer **Open Patient 360** and **Start Encounter** directly.
5. Offer inline minimal patient creation when no match exists.
6. Ask New treatment chain versus Continue active treatment chain.
7. Never silently merge identities or link records across organizations.

### Clinical-first Patient 360

Sticky patient header:

- Name, age, sex, patient ID and contact.
- Tags and important alerts.
- Allergies displayed prominently.
- Last visit and active treatment-chain summary.
- Start encounter, schedule appointment, add follow-up, add vitals and upload document actions according to permission.

Default clinical summary:

- Active problems/treatment chains.
- Current and recent medication.
- Last encounter summary.
- Latest vitals and meaningful trends.
- Pending follow-ups and upcoming appointment.
- Recent investigations/documents.

Patient 360 tabs:

- Overview.
- Timeline.
- Encounters.
- Prescriptions.
- Vitals.
- Appointments and follow-ups.
- Documents.
- Billing when permitted.

Administrative information remains available but must not displace the clinical summary.

### Unified encounter-start decision

Every entry point—queue, appointment, Patient 360, follow-up or patient search—uses the same flow:

1. Confirm the patient.
2. Identify source: appointment, follow-up or walk-in.
3. Select New problem/new treatment chain or Continue treatment.
4. If continuing, choose an active chain with diagnosis/problem, last visit and status visible.
5. Confirm visit reason and consultation mode.
6. Create one encounter atomically and open it.

Repeated clicks and concurrent requests must resume the existing encounter rather than create duplicates.

### Redesigned consultation workspace

Persistent context:

- Patient identity, age and sex.
- Allergies, tags and critical alerts.
- Appointment, follow-up or walk-in source.
- Selected treatment chain and previous encounter link.
- Encounter state and visible save state.

Recommended clinical sequence:

1. Visit reason and chief complaint.
2. Vitals.
3. History and observations.
4. Examination and body chart.
5. Assessment/diagnosis.
6. Treatment plan.
7. Prescription with visible strength, dosage, frequency, duration and instructions.
8. Investigations, procedures and attachments.
9. Advice and patient instructions.
10. Follow-up plan.
11. Review and complete.

Consultation UX requirements:

- Section navigation and completion indicators.
- Draft preservation and visible save status.
- Compact prior-encounter context in a side panel/drawer.
- Minimal scrolling for typical consultations.
- Keyboard-friendly fields and sensible defaults.
- Clear Save Draft versus Complete Encounter actions.
- Completion review that flags missing critical information without forcing irrelevant fields.
- Completed encounters remain immutable; corrections use append-only amendments.

## 8. Reception follow-up workspace

### Views

- Due today.
- Overdue.
- Upcoming.
- Awaiting patient confirmation.
- Converted to appointment.
- Completed, missed and cancelled.

### Actions

- Create follow-up for a patient, with doctor, target date, reason and priority.
- Record contact attempt and outcome.
- Confirm with patient.
- Convert to appointment using authoritative service duration and live availability.
- Mark arrived directly when clinic policy allows a follow-up walk-in.
- Reschedule, miss or cancel with reasons.

### Continuity requirements

- Preserve source encounter and treatment-chain links.
- Conversion creates exactly one appointment even on double-click/concurrent requests.
- If the patient arrives without a converted appointment, starting the encounter still uses the correct treatment chain.
- The doctor sees the follow-up context in the queue and encounter-start decision.

## 9. Shared invoicing and billing workspace

Build one invoice system and presentation used by Reception, Doctor and Clinic Admin, adapted by permission and entry point.

### Invoice entry points

- From a Clinical complete queue card.
- From an encounter after completion.
- From Patient 360.
- From the Billing invoice list.
- From an appointment/visit when advance or pre-consultation billing is required.

### Invoice creation layout

#### Header

- Patient.
- Visit/appointment/encounter reference.
- Invoice branch and legal entity/template.
- Invoice date, due date and currency.
- Payer/contact details where supported.

#### Structured item picker

Tabs or filters:

1. **Services** — active clinic service catalog.
2. **Products** — active non-pharmacy clinic product catalog.
3. **Custom item** — permission-controlled manual description and price.

Search results show name, code/SAC/HSN, category, unit price, tax and available quantity information when inventory tracking is later enabled.

#### Invoice lines

Each line contains:

- Source type: service, product or custom.
- Stable source ID and an immutable invoice snapshot.
- Description.
- Quantity and unit.
- Unit price.
- Discount, with permission and reason when required.
- Tax mode/rate and HSN/SAC.
- Line subtotal, tax and total.
- Rendered-by/doctor attribution for services when relevant.

#### Summary and actions

- Subtotal.
- Line and invoice discounts.
- CGST/SGST, IGST or configured tax breakdown.
- Rounding adjustment if enabled.
- Grand total.
- Already collected/advance amount.
- Balance due.
- Save Draft, Issue Invoice and Issue & Collect.

### Service-rendering behavior

- The system suggests the booked service and encounter-recorded procedures/services.
- Suggested items are not silently billed; the user confirms them.
- The user can add additional services actually rendered.
- Cancelling/removing a suggested line does not alter the clinical encounter.
- The invoice stores a snapshot so later catalog price/name changes do not rewrite history.

### Product behavior

- Introduce a clinic product catalog for non-pharmacy items such as braces, consumables, devices, reports or packages sold by the clinic.
- Minimum catalog fields: product ID, name, code/SKU, category, unit, selling price, tax mode/rate, HSN/SAC, active/archive status and branch availability.
- Inventory/stock deduction should be a separate opt-in phase. The first billing release may invoice products without claiming inventory management.
- Medicines must not be routed through this catalog as a hidden Pharmacy/POS implementation.

### Collection workspace

- Cash.
- Card terminal.
- Offline UPI reference.
- Bank transfer.
- Cheque.
- Insurance/other configured methods.
- Razorpay only when the clinic's integration is configured and verified.
- Partial payment and split payments.
- Receipt generation after each successful collection.
- Outstanding balance and payment timeline.

### Corrections and refunds

- Draft invoices may be freely edited within permission.
- Issued unpaid invoices follow controlled edit/cancel rules.
- Paid invoices cannot be silently rewritten.
- Refunds reference the exact payment and invoice and retain reason, actor, provider status and reconciliation state.
- Credit notes should be planned if tax/accounting requirements demand them; do not simulate a credit note by mutating a historical paid invoice.

## 10. Doctor billing experience

Billing must not dominate the clinical workspace.

- During the encounter, the doctor may record services/procedures rendered.
- At completion, show a compact **Billing handoff** summary.
- In a clinic with reception, default action is **Send to front desk**.
- In a doctor-only clinic, or when the doctor has permission, actions include **Prepare invoice** and **Issue & collect**.
- The doctor can see invoice/payment status from Patient 360 when permitted.
- Financial reports, refunds and reconciliation remain hidden unless explicitly granted.

## 11. Reception billing experience

- Front Desk shows patients whose clinical work is complete but invoice action is pending.
- Opening billing loads the patient/visit and suggested services automatically.
- Reception confirms items, adds permitted products/custom items, issues the invoice and collects.
- Reception can reprint/share invoices and receipts within permission.
- Refunds, cancellations, discounts and price overrides require their respective permissions and audit reasons.

## 12. Admin relationship

Clinic Admin continues to own configuration and oversight:

- Service catalog and pricing.
- Product catalog and pricing.
- Invoice template, tax and numbering rules.
- Role permissions and doctor-only/reception operating mode.
- Discount/override limits.
- Payment methods and gateway integrations.
- Billing reports, reconciliation and exception handling.

Doctor and Reception use the same underlying visit and billing records. The Admin area is not a third implementation.

Clinic Admin may also perform the shared Reception operations when permitted; those actions must use the same screens/contracts or embedded shared components, not legacy Admin-only substitutes.

## 13. Permissions matrix

Permissions should be capability-based instead of inferred only from role names.

| Capability | Reception | Doctor | Clinic Admin |
|---|---:|---:|---:|
| Search/register patient | Configurable | Configurable | Yes |
| Book/reschedule appointment | Yes | Configurable | Yes |
| Check in / register walk-in | Yes | Yes | Yes |
| Manage queue | Yes | Own queue/visits | Yes |
| Start/edit clinical encounter | No | Yes | Configurable clinical role only |
| View protected clinical content | No by default | Yes within scope | Permission-controlled |
| Create/convert follow-up | Yes | Yes | Yes |
| Record rendered services | No/confirm only | Yes | Configurable |
| Draft/issue invoice | Yes | Configurable | Yes |
| Collect payment | Yes | Configurable | Yes |
| Apply discount/price override | Configurable | Configurable | Yes |
| Refund/cancel paid transaction | Restricted | Restricted | Yes/permission |
| Reconcile/end-of-day | Configurable | No by default | Yes |

## 14. Data and API additions to evaluate

Reuse existing appointment, follow-up, encounter, patient and billing endpoints. Add focused contracts where necessary:

- Visit/queue record and state-transition API.
- Doctor Today and Reception Today aggregation APIs.
- Atomic check-in/register-walk-in action.
- Atomic start-or-resume encounter action linked to visit/source.
- Follow-up-arrival action without forced appointment conversion.
- Rendered-services record or encounter service/procedure lines.
- Non-pharmacy product catalog.
- Invoice suggestion endpoint for a visit/encounter.
- Invoice lines with typed source and immutable snapshots.
- Billing-handoff status on the visit.
- Idempotency keys and unique constraints for transitions, invoice issue, collections, conversion and refunds.

Do not introduce a broad new data model until existing collections and migration compatibility are mapped in Phase 1.

## 15. Master implementation program

The original eight-phase Doctor program is fully retained inside this coordinated program:

| Original Doctor phase | Master-plan delivery phase |
|---|---|
| 1. Workflow contract and UX specification | Master Phase 1 |
| 2. Doctor workspace foundation | Master Phase 4 |
| 3. Queue and appointment workflow | Master Phases 2–4 |
| 4. Walk-in and returning-patient workflow | Master Phases 2 and 4 |
| 5. Doctor Patient 360 | Master Phase 4 |
| 6. Encounter workspace redesign | Master Phase 4, with dedicated clinical workstream |
| 7. Follow-up and continuity workspace | Master Phase 5 |
| 8. QA, migration and release | Master Phase 9 |

### Phase 1 — Unified workflow contract

- Confirm visit states, queue ownership and clinic operating modes.
- Map current data/API behavior and migration rules.
- Freeze Doctor/Reception permission matrix.
- Produce Doctor Today, Reception Today and shared visit-state wireframes.

### Phase 2 — Shared visit and queue foundation

- Add the visit/queue contract and atomic transitions.
- Add Today aggregation APIs.
- Implement reusable patient search, arrival and queue components.
- Preserve branch and tenant boundaries.

### Phase 3 — Reception workspace rebuild

- Front Desk / Today.
- Appointment arrivals and walk-ins.
- Queue assignment and progress.
- Patient quick-create/search.
- Responsive desktop/tablet workflow.

### Phase 4 — Doctor workspace foundation

- Implement the complete Doctor Today, quick-start, Patient 360 and encounter-workspace design specified in this master plan.
- Consume the same queue/visit source.
- Add direct doctor-managed arrival for clinics without reception.

### Phase 5 — Follow-up continuity

- Reception and Doctor follow-up views.
- Contact/confirmation workflow.
- Convert to appointment or mark arrived directly.
- Preserve treatment-chain linkage and concurrency safety.

### Phase 6 — Billing catalog foundation

- Refine service billing metadata.
- Add non-pharmacy product catalog.
- Add typed, snapshot-based invoice lines.
- Add permissions for price/discount/custom-item overrides.

### Phase 7 — Invoice workspace rebuild

- Shared service/product item picker.
- Visit/encounter suggestions.
- Draft, issue and issue-and-collect workflows.
- Doctor billing handoff and Reception billing queue.
- Receipts, balances and history.

### Phase 8 — Corrections, reconciliation and reporting

- Controlled cancellation/refund/credit-note decisions.
- End-of-day collection view.
- Reconciliation and exception states.
- Service/product/doctor/payment breakdowns.

### Phase 9 — End-to-end QA and rollout

- Doctor-only clinic journeys.
- Reception-managed clinic journeys.
- Mixed-operation journeys.
- Concurrent check-in/start/follow-up-conversion/invoice-payment tests.
- Role, tenant, audit and immutable-history tests.
- Desktop/tablet/browser acceptance.
- Feature-flagged migration or controlled cutover.

## 16. Master acceptance journeys

The original 14 Doctor acceptance journeys remain mandatory and are incorporated into the combined list below. They are not replaced by reception or billing tests.

1. Reception checks in an online appointment; the patient appears once in the correct doctor's queue.
2. Doctor checks in their own patient when reception is absent.
3. Reception registers a walk-in and assigns the correct doctor/service.
4. Doctor registers a walk-in, starts the encounter and never needs to create an appointment.
5. Doctor starts/resumes the same encounter without duplicates.
6. Reception creates a follow-up and later converts it into one valid appointment.
7. A follow-up patient can arrive directly and continue the original treatment chain.
8. Reception sees visit state but cannot access or edit clinical notes.
9. Doctor completes an encounter and sends billing to the front desk.
10. Doctor-only clinic completes and collects the invoice without changing portals.
11. Invoice is built from a catalog service and stores an immutable price/tax snapshot.
12. Invoice combines services, non-pharmacy products and an authorized custom item.
13. Partial/split collections produce correct balances and receipts.
14. Refund/cancellation rules preserve exact payment and invoice history.
15. Cross-branch/organization manipulation is denied.
16. Double-click and concurrent requests do not duplicate visits, encounters, appointments, invoices, payments or refunds.
17. Every important action records actor, role, branch, source and timestamp.
18. Both operating models work on standard desktop and tablet layouts.

### Original Doctor acceptance set retained verbatim in intent

1. Doctor creates a new patient and starts a walk-in encounter without an appointment.
2. Doctor finds an existing patient and starts a new treatment chain.
3. Doctor finds an existing patient and continues a selected treatment chain.
4. Receptionist checks in an online appointment; doctor sees it and starts the linked encounter.
5. Doctor checks in and treats an appointment without receptionist involvement.
6. Starting twice resumes the same open encounter and never creates duplicates.
7. Doctor completes an encounter and schedules a linked follow-up.
8. Returning follow-up opens in the correct treatment chain.
9. Patient 360 displays allergies, tags, history, prescriptions, vitals, documents and follow-ups correctly.
10. Receptionist cannot edit clinical content.
11. Cross-organization access is denied from search, URL manipulation and APIs.
12. Completed encounters require append-only amendment.
13. All important transitions are audited.
14. The complete workflow works on a typical clinic desktop and tablet viewport.

## 17. Product decisions to confirm before implementation

The first eight decisions below are the original Doctor workflow decisions, now expanded only where Reception/Billing coordination needs more precision.

1. Queue ownership: doctor-specific by default, with optional room/branch configuration?
2. Can reception reassign a checked-in patient after arrival, and until which state?
3. Should every walk-in receive a queue token?
4. Can reception/nursing staff enter vitals before consultation, and should a future Nurse role be planned?
5. Which clinical fields are mandatory before encounter completion?
6. Should doctor visibility include all branch patients or only assigned/previously treated patients?
7. Which doctor billing permissions are enabled by default in doctor-only clinics?
8. Can reception change service prices, discounts and taxes, or only select catalog values?
9. Which non-pharmacy products are expected initially, and is stock tracking explicitly deferred?
10. Should invoice generation normally occur after Clinical complete, or can reception take advance/prepayment before consultation?
11. Are credit notes required in the first release for GST/accounting compliance?
12. Should the redesigned portals launch behind feature flags for pilot clinics before replacing the current UI?

## 18. Recommended execution order

Do not start with invoice visuals or separate Doctor/Reception dashboards. First freeze the shared Visit state machine, role permissions and billing-line contract. Then implement the Reception Today and Doctor Today experiences against those shared foundations. This prevents duplicate workflows and keeps doctor-only and reception-managed clinics consistent.
