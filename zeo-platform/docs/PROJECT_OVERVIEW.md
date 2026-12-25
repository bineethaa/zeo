# Project Overview

## What the app is
MediGenie is a comprehensive, multi-tenant SaaS application designed for clinics and healthcare providers. It serves as a unified clinic management and appointment booking system, enabling healthcare professionals to digitize their operations, patient records, billing, and scheduling.

## Main purpose of the system
The system aims to streamline healthcare delivery by bridging the gap between patients, front-desk staff, and doctors. It provides end-to-end operational tools from appointment booking and encounter documentation (EHR) to billing, payments, and follow-ups. Furthermore, it allows Super Admins to manage multiple clinics, subscription plans, and platform-wide configurations.

## Target Users
- **Super Admins**: Platform owners who manage the SaaS offering, onboard clinics, manage pricing plans, and monitor global usage and revenue.
- **Clinic Admins**: Clinic owners or managers who oversee the operations of a single clinic, manage staff, configure services, and track clinic revenue.
- **Doctors**: Healthcare providers who conduct consultations, write clinical notes, prescribe medications, and track patient treatment chains.
- **Receptionists/Front Desk**: Staff who handle appointment queues, check-ins, patient registration, and invoice generation/payment collection.
- **Patients**: End-users who book appointments, view their medical history, access prescriptions, and track invoices.

## Core Modules
1. **Multi-Tenant Architecture & RBAC**: Strict data isolation per clinic with granular Role-Based Access Control.
2. **Patient 360° Profile**: A centralized view of a patient's demographics, medical history, encounters, vitals, prescriptions, and billing.
3. **Appointment & Scheduling Engine**: Calendar management, slot generation, conflict resolution, and status tracking (Scheduled, Checked In, In Consultation, Completed, No Show).
4. **Clinical Encounter & EHR**: Documentation of chief complaints, observations, diagnosis, treatment chains, and prescriptions.
5. **Billing & Payments**: Invoice generation, discount handling, tax calculation, and payment collection.
6. **Follow-ups & Treatment Chains**: Grouping multiple encounters under a single diagnosis/treatment plan and scheduling future touchpoints.
7. **Platform Subscriptions**: Stripe/Razorpay powered SaaS subscription billing for clinics.

## Current App Status (as of 2026-07-03, Codex handover)
- **Fully Working**:
  - Authentication (JWT with `sessionStorage`, migrated from `localStorage` — see `SECURITY.md`) + optional Emergent-managed Google Sign-In for the Patient Portal.
  - RBAC & Tenant Isolation, including per-clinic editable overrides of shared system roles.
  - Super Admin Dashboard (Clinics, Plans, Audit logs, Encounters, Webhook Events dashboard with replay).
  - Clinic Admin Dashboard (Staff, Doctors, Services, Roles, Website CMS full CRUD, Subscription self-upgrade).
  - Appointment Booking & Receptionist Check-in Queue, with async (non-blocking) Google Calendar sync + retry.
  - Doctor Encounter Flow (Opening, Documenting, Closing encounters, Linking to Treatment Chains) + private iCal subscription feed.
  - Billing & Invoicing (Creation, Payment collection).
  - Patient 360 View.
  - Real Integrations (Stripe, Twilio, Sendgrid) securely processed via the Integration Engine.
  - Public Clinic Website (Dynamic, multi-page, plan-gated CMS with theme support, gallery, FAQs/testimonials).
  - Backend pytest suite (`/app/backend/tests/`) — the 2 files flagged going into Codex handover are fixed and verified stable; see `TESTING_REPORT.md` and `CHANGELOG.md` "Session N+3".
- **Partially Working / Under Construction**:
  - Document Uploads inside Patient 360 (UI placeholders present).
  - Advanced Analytics & AI Usage Dashboard.
  - Frontend checkout UI for online payments (backend payment intent/webhook/verify endpoints exist and are tested; plan upgrades and appointment payments currently settle by invoice rather than a synchronous card-payment UI).
- **Known, documented, non-blocking**:
  - Cross-origin CORS adjustments via K8s ingress (Blocked pending infra config updates, see `SECURITY.md`).
  - ~93 non-critical React hook dependency warnings (cosmetic, explicitly deferred by the user).
  - Aggregate login-rate-limit fragility when running the entire ~30-file legacy `tests/` folder in one `pytest` invocation (see `KNOWN_ISSUES_AND_PENDING_WORK.md`).