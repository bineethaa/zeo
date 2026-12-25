# Production Mutation Acceptance — 2026-09-01

## Scope and safety

The user authorized controlled writes against synthetic QA records because the service is not yet live. All clinical writes used the dedicated team QA clinic. Super Admin mutations used a newly created disposable clinic. Two retry clinics created while correcting acceptance-script assumptions were soft-deleted after the successful run.

## Passed production journeys

- Receptionist and public appointment creation.
- Reception check-in and walk-in registration.
- Duplicate-patient prevention returned HTTP 409 for an existing email/phone identity.
- Encounter completion with all seven vitals.
- New and continuing treatment chains.
- Slot-based follow-up creation and conversion.
- Patient invoice issue, partial payment, full payment, receipt and offline refund.
- Clinic application review, package review, approval, activation and administrator activation.
- Plan assignment, plan change and restoration.
- Super Admin impersonation start, authenticated context verification and safe exit.
- User deactivation, reactivation and password reset.
- Platform invoice creation and full payment allocation.
- Failed-webhook replay through the authenticated Super Admin API: unmatched payment stayed failed; matched synthetic Razorpay event processed and updated its synthetic transaction. Records were removed after verification.

## Production evidence IDs

- Retained disposable Super Admin QA clinic: `clinic_6b88a1e059dc`
- Clinic application: `app_ae99d5423f9d`
- Clinic administrator: `user_8746d9b6b84d`
- Platform invoice: `pbinv_9f216681a31b`
- Platform payment: `pbpay_11644a947237`
- Latest manual appointment: `appt_1a6dd75f834d`
- Latest public appointment: `appt_d4a1ede4f6d7`
- Latest checked-in encounter: `enc_e486e02c276b`
- Latest walk-in visit: `visit_b9618232e91b`

Earlier clinical/billing acceptance evidence:

- Completed encounter: `enc_c9b51aadb5bf`
- Continuing-chain encounter: `enc_cc87ef6a5274`
- Treatment chain: `chain_c2ce049a1657`
- Follow-up: `fu_9efb315f14ce`
- Converted appointment: `appt_f78801bfbc54`
- Patient invoice: `inv_9c7da8fbe5ae`
- Payments: `pay_37624d1b01f1`, `pay_2180be18edc9`
- Receipt: `rct_54c0772b7047`
- Refund: `ref_698d34f1da9d`

## External-provider result

Production currently has no enabled credentials for Razorpay, email, SMS, WhatsApp or Google OAuth. The application returned safe, explicit results:

- Email: `unconfigured`
- SMS: `unconfigured`
- WhatsApp: `unconfigured`
- Google OAuth: HTTP 400, integration not configured
- Razorpay order: `unconfigured`

Therefore real Razorpay test settlement, failed payment, provider refund, webhook-signature/duplicate delivery behavior, actual message delivery, Google calendar OAuth and online-consultation provider acceptance remain pending. They require provider test credentials and cannot be certified from synthetic or unconfigured behavior.

## Reusable acceptance scripts

- `backend/tests/manual_live_write_acceptance.py`
- `backend/tests/manual_live_clinical_billing_acceptance.py`
- `backend/tests/manual_live_superadmin_acceptance.py`
- `backend/tests/manual_live_provider_blocker_acceptance.py`
- `backend/tests/manual_live_webhook_replay_smoke.py`

Secrets are supplied only through environment variables. All five scripts passed Python compilation after the run.
