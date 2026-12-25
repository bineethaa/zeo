# Features Documentation

This document outlines the features present in the MediGenie platform, grouped by the primary roles that interact with them. Note that permissions overlap based on the exact RBAC assignments in `/app/backend/permissions.py`.

## 1. Super Admin Features
- **SaaS Platform Dashboard**: View aggregate platform statistics, clinic growth, and global revenue.
- **Clinic Management**: Onboard new clinics, edit clinic settings, suspend/disable clinics, and manage trial extensions.
- **Plan & Subscription Management**: Create and edit pricing plans, manage feature flags, trials, and active-branch capacity. Public pricing cards display each plan's configured branch allowance.
- **Global Patient & Encounter Directory**: Filter and view patients and encounters across the platform *strictly* by selecting a specific `clinic_id` context.
- **Platform Integrations**: Configure global API keys for Stripe, Razorpay, Twilio, SendGrid via secure encrypted storage.
- **Webhook Events Dashboard**: Inspect Stripe/Razorpay webhook events (payload, status), replay failed ones without needing provider-side resend.
- **Audit Logs & Diagnostics**: View detailed system actions and system health diagnostic data.

## 2. Clinic Admin Features
- **Clinic Dashboard**: View today's appointments, waiting patients, open encounters, and daily/monthly revenue.
- **Website CMS**: Full CRUD for public-facing clinic websites — theme, page content editing (Hero/About text, section headings), FAQs, testimonials, and photo gallery (dependent on SaaS plan allocation).
- **Staff & Doctor Management**: Add receptionists, nurses, and doctors. Configure doctor schedules as multiple available working blocks per day; gaps become unlimited breaks. Appointment length, post-appointment gap, cross-branch travel time, daily capacity, online availability, blocked slots, and leave are supported.
- **Service Management**: Define consultation services, durations, and pricing. Assign specific doctors to services.
- **Role Management**: Create custom roles, override permissions for specific users, and directly edit any shared system role (Doctor, Receptionist, etc. — except Super Admin) via a tenant-safe clinic-specific override.
- **Plan & Subscription Self-Upgrade**: Browse the active plan catalog and switch plans without needing Super Admin involvement.
- **Encounter & Billing Oversight**: Monitor all ongoing encounters and invoices generated within the clinic.

## 3. Doctor Features
- **Doctor Dashboard**: View personalized metrics, upcoming appointments, and pending follow-ups.
- **Calendar Subscription**: A private, token-gated `.ics` feed URL to subscribe to their appointment schedule from Google/Apple/Outlook calendar apps.
- **Appointment Queue**: See checked-in patients waiting for consultation.
- **Encounter Management (EHR)**: 
  - Start an encounter (status becomes `in_consultation`).
  - Document chief complaints, symptoms, vitals, diagnosis, and internal notes.
  - Write prescriptions.
  - Link the encounter to a new or existing Treatment Chain.
  - Close the encounter (status becomes `Completed`), passing it to billing.
- **Patient 360**: Access a comprehensive medical history of the patient.

## 4. Receptionist Features
- **Front Desk Dashboard**: View the queue of today's patients and pending invoices.
- **Appointment Booking**: Schedule appointments manually on behalf of patients using the same authoritative availability blocks as public booking and follow-up conversion.
- **Check-In Flow**: Mark patients as "Checked In" upon arrival, which automatically initiates a draft encounter.
- **Billing Queue**: Generate invoices for completed encounters, apply discounts, and record payments (Cash, Card, UPI).

## 5. Patient Features
- **Patient Portal**: Secure login for patients to access their own records.
- **Dynamic Clinic Websites**: Public-facing multi-page clinic websites showcasing services, doctors, testimonials, and integrated online booking.
- **Online Booking**: Intelligent scheduling integrated across doctor/service profiles, excluding every gap between working blocks plus leave, blocked time, and existing cross-branch appointments.
- **Medical Records**: View past encounter summaries, prescriptions, and follow-ups.
- **Invoices & Receipts**: View and download billing history.

## Common Architecture Components
- **Integration Engine**: Handles real REST SDK calls to 3rd party providers using Fernet symmetric encryption for credentials.
- **Async Calendar Sync Worker**: Google Calendar sync runs off the request path with automatic retry/backoff (see `calendar_sync_worker.py`).
- **Audit Logging**: Every critical action (login, create, edit, check-in, payment) is logged to the `audit_logs` collection.

*For the full change history behind these features, see `CHANGELOG.md`.*
