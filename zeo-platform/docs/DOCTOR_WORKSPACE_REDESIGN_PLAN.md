# Doctor Workspace Redesign Plan

**Prepared:** 2026-08-15  
**Status:** Product plan for the next session; implementation not started  
**Direction:** Replace the current doctor-facing workspace rather than cosmetically modifying it

> **2026-08-28 master-plan note:** The complete Doctor plan has now been incorporated into `docs/DOCTOR_RECEPTION_WORKFLOW_AND_BILLING_PLAN.md`, which is authoritative for implementation. This document remains the original Doctor-planning record.

## Product objective

Create a doctor workspace that follows the consultation journey from patient arrival to clinical completion. A doctor must be able to work independently without creating an appointment first, while the same workspace must also support clinics where reception manages appointments and check-in.

The workspace should answer four questions immediately:

1. Who is waiting for me now?
2. Which patient do I need to open?
3. Is this a new clinical problem or a continuation of an existing treatment chain?
4. What must I complete before this patient leaves?

## Current-state assessment

The current portal has separate pages for overview, appointments, encounters, treatment chains, patients and billing. Patient 360 and direct encounter creation are technically available, but the workflow is fragmented and the important actions are not prominent.

Existing backend capabilities that should be preserved and reused include:

- Patient search and Patient 360.
- Direct encounter creation without an appointment.
- Appointment check-in and encounter creation from an appointment.
- Explicit new-treatment-chain versus existing-chain selection.
- Open encounter editing, completion and append-only amendments.
- Prescriptions, medication autocomplete, body charts and documents.
- Follow-up creation and conversion to a future appointment.
- Receptionist and doctor role boundaries.
- Branch, tenant and audit controls.

The redesign is therefore primarily a workflow, navigation and presentation rebuild, with focused API additions where a single doctor-workspace query or atomic transition is missing.

## Required clinical workflows

### Flow A — Doctor-managed walk-in

1. Doctor opens the workspace.
2. Doctor searches by patient name, phone, patient ID or tag.
3. If the patient exists, the doctor opens the patient summary or starts immediately.
4. If the patient is new, the doctor creates a minimal patient record without leaving the workflow.
5. The system asks:
   - Start a new treatment chain.
   - Continue an existing active treatment chain.
6. The encounter opens immediately. No appointment is required.
7. Doctor records clinical details, prescription, investigations and advice.
8. Doctor optionally schedules a follow-up or appointment.
9. Doctor completes the encounter.

### Flow B — Online or staff-booked appointment

1. Patient books online or reception books internally.
2. Receptionist or doctor marks the patient checked in.
3. The patient appears in the doctor's live queue.
4. Doctor opens the queue card and reviews a compact patient snapshot.
5. Doctor starts the encounter. Appointment, patient, doctor, branch and service are linked automatically.
6. Doctor chooses a new treatment chain or an existing chain when appropriate.
7. Doctor completes the clinical encounter and schedules the next follow-up.
8. Appointment and queue state update consistently.

### Flow C — Returning patient

1. Doctor searches for or selects the patient from recent patients, queue or follow-ups.
2. Patient snapshot shows active treatment chains, last encounter, current medications, allergies, alerts and pending follow-ups.
3. Doctor selects:
   - New encounter for a new problem.
   - Follow-up encounter in a selected treatment chain.
4. The encounter opens with relevant prior context visible but not copied as new clinical facts without confirmation.

### Flow D — Scheduled follow-up arrives

1. Follow-up appears in the doctor dashboard and patient timeline.
2. Doctor or receptionist can convert it to an appointment or mark the patient arrived directly.
3. Starting the encounter automatically links the follow-up, source encounter and treatment chain.
4. Completing the visit closes or reschedules the follow-up without creating duplicates.

## New doctor information architecture

Replace the current navigation with:

1. **Today** — live working dashboard and patient queue.
2. **Patients** — search, recent patients, create patient and Patient 360.
3. **Clinical Records** — open, draft and completed encounters; treatment chains available as a clinical-history view rather than a disconnected primary module.
4. **Follow-ups** — due, overdue, upcoming and contact status.
5. **Schedule** — appointments, availability and online consultations.
6. **Billing** — visible only when the doctor has billing permission.
7. **My Profile & Settings** — profile, signature, preferences and calendar subscription.

Treatment chains remain an important clinical concept, but should be presented inside patient history and encounter-start decisions instead of requiring doctors to understand a separate administrative page first.

## Doctor “Today” dashboard

### Persistent top actions

- Global patient search.
- **Start walk-in encounter** primary button.
- **Add patient** secondary button.
- Branch selector where applicable.
- Current date, doctor availability state and assistant access.

### Live queue

Each patient card should show:

- Queue number and arrival time.
- Patient name, age, sex and patient ID.
- Appointment time and service, or a clear Walk-in label.
- Visit reason/chief complaint when available.
- New patient or returning patient.
- Important allergies and clinical-alert indicator.
- Waiting duration.
- Current state: booked, arrived, ready, in consultation or completed.
- Actions: view snapshot, start/resume encounter, mark no-show where permitted.

### Work requiring attention

- Draft/open encounters.
- Overdue follow-ups.
- Results or documents awaiting review, when implemented.
- Incomplete prescriptions or unsigned encounter summaries, when applicable.

### Supporting dashboard sections

- Today's remaining appointments.
- Recent patients for fast reopening.
- Follow-ups due today and this week.
- Compact daily totals; analytics should not dominate the doctor's working screen.

## Patient search and quick-start drawer

The doctor should not need to visit a separate patient-list page before starting care.

The quick-start interaction should:

1. Search name, phone, email, patient ID and tags.
2. Display duplicate warnings and branch membership safely.
3. Show a compact clinical preview for each result.
4. Offer **Open Patient 360** and **Start Encounter** directly.
5. Offer inline minimal patient creation when no match exists.
6. Ask for new versus existing treatment chain before encounter creation.
7. Never silently merge identities or attach records across organizations.

## Doctor-focused Patient 360

### Sticky patient header

- Name, age, sex, patient ID and contact.
- Tags and important alerts.
- Allergies prominently displayed.
- Last visit and active treatment-chain summary.
- Primary actions: Start encounter, schedule appointment, add follow-up, add vitals and upload document.

### Default clinical summary

- Active problems/treatment chains.
- Current and recent medications.
- Last encounter summary.
- Latest vitals and meaningful trend indicators.
- Pending follow-ups and upcoming appointment.
- Recent investigation/documents.

### Tabs

- Overview.
- Timeline.
- Encounters.
- Prescriptions.
- Vitals.
- Appointments and follow-ups.
- Documents.
- Billing, only with permission.

The default view should be clinical and concise. Administrative details should remain available without displacing clinical information.

## Encounter workspace

The encounter page should behave like a single consultation workspace.

### Persistent context

- Patient identity, age and sex.
- Allergies, tags and critical alerts.
- Appointment/walk-in source.
- Selected treatment chain and previous encounter link.
- Encounter state and save state.

### Recommended clinical sequence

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

### UX requirements

- Section navigation with completion indicators.
- Draft preservation and visible save status.
- Compact previous-encounter context in a side panel or drawer.
- Minimal scrolling for common consultations.
- Keyboard-friendly fields and sensible defaults.
- Clear distinction between Save Draft and Complete Encounter.
- Completion review that identifies missing critical information without forcing irrelevant fields.
- Completed encounters immutable, with the existing amendment workflow retained.

## Encounter-start decision

Every entry point—queue, appointment, Patient 360, follow-up or patient search—must use one consistent start flow:

1. Confirm patient.
2. Identify source: appointment, follow-up or walk-in.
3. Select New problem/new treatment chain or Continue treatment.
4. If continuing, select from active chains with diagnosis, last visit and status visible.
5. Confirm visit reason and consultation mode.
6. Create one encounter atomically and open it.

Repeated clicks or concurrent requests must not create duplicate encounters.

## Reception and doctor collaboration

- Either authorized role may mark an appointment checked in.
- Reception manages arrival and queue order but cannot edit clinical content.
- Doctor can also check in a patient when working alone.
- Starting an encounter changes the patient to In consultation.
- Completing the encounter changes the queue visit to Completed.
- If an encounter remains open, the queue must show Resume encounter rather than Start encounter.
- Queue changes should be visible without a full-page refresh; polling is acceptable initially, with realtime updates as a later enhancement.

## Permissions and safety

- A doctor sees only permitted organization/branch patients and assigned clinical work.
- Cross-organization patient search and record access remain denied.
- Reception may view encounter status and permitted summaries but not modify clinical notes.
- Billing, document and sensitive-profile actions remain permission-controlled.
- Encounter creation, chain selection, check-in, completion and follow-up scheduling remain audited.
- Completed clinical records remain immutable except through append-only amendments.

## Proposed implementation phases

### Phase 1 — Workflow contract and UX specification

- Confirm terminology, queue states and role permissions.
- Produce desktop/tablet wireframes for Today, quick start, Patient 360 and encounter workspace.
- Inventory existing APIs and identify only the missing aggregations/transitions.
- Freeze acceptance criteria before implementation.

### Phase 2 — Doctor workspace foundation

- Create a new doctor layout and navigation.
- Add the doctor Today aggregation endpoint.
- Implement global patient search and quick-start drawer.
- Add responsive loading, empty and error states.

### Phase 3 — Queue and appointment workflow

- Unified check-in for doctor and receptionist.
- Live queue with appointment and walk-in sources.
- Atomic start/resume encounter behavior.
- Correct queue state transitions and audit records.

### Phase 4 — Walk-in and returning-patient workflow

- Minimal inline patient creation.
- Direct encounter without appointment.
- New-versus-existing treatment-chain selector.
- Idempotency and concurrency protection.

### Phase 5 — Doctor Patient 360

- Replace the doctor presentation with a clinical-first summary.
- Add sticky actions and active-treatment context.
- Preserve permission-aware access to all existing history modules.

### Phase 6 — Encounter workspace redesign

- Reorganize the existing encounter capabilities into the consultation sequence.
- Add save-state visibility, section progress and completion review.
- Retain medication, body-chart, follow-up and amendment integrity behavior.

### Phase 7 — Follow-up and continuity workspace

- Due/overdue/upcoming follow-up views.
- Direct arrival or appointment conversion.
- Source encounter and treatment-chain continuity.
- Duplicate-conversion and race protection.

### Phase 8 — QA, migration and release

- Role-based API tests.
- True concurrent start/conversion tests.
- Doctor and receptionist browser journeys.
- Tablet and desktop usability checks.
- Accessibility and keyboard checks.
- Cumulative regression and production smoke testing.
- Release behind a temporary doctor-workspace feature flag if a gradual rollout is needed.

## Minimum acceptance journeys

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

## Decisions to confirm at the start of the next session

1. Whether the queue is doctor-specific, room-specific, branch-wide, or configurable.
2. Whether reception can assign/reassign a checked-in patient to a doctor.
3. Whether walk-ins need a queue token and optional service/fee before consultation.
4. Whether vitals are normally entered by reception/nursing staff before the doctor opens the encounter.
5. Which fields are mandatory before an encounter can be completed.
6. Whether doctors can see every branch patient in the organization or only patients with an established relationship/assignment.
7. Whether billing should remain visible in the doctor's navigation by default or only through permission and clinic preference.
8. Whether the first release should replace the current doctor portal immediately or run behind a feature flag for controlled acceptance.

## Recommended starting position

Begin with Flow A and Flow B together. They define the shared patient-arrival and encounter-start contract. Do not redesign visual cards in isolation before this contract is fixed; otherwise the new portal will preserve the same fragmented workflow with a different appearance.
