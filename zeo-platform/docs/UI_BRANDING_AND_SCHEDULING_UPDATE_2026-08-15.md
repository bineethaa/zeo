# UI, Branding, Pricing, and Scheduling Update — 2026-08-15

This document records the website and scheduling work completed on 15 August 2026.

## Brand assets and public website

- Replaced the three shared mascot assets in `frontend/public/mascot/` with the approved black-haired MediGenie artwork.
- `main.png` is the standing full-body pose, `avatar.png` is the close-up pose, and `empty.png` is the crossed-arms pose.
- Mascot URLs are versioned in `frontend/src/components/Mascot.jsx` to prevent stale browser/CDN assets.
- Increased the public-header wordmark by 25%, enlarged hero/footer/login mascot placements, enlarged the footer wordmark, and added a mascot to the footer.
- Removed the lamp artwork from the hero while retaining the circular decorative bubble.
- Centred a larger MediGenie logo above “Welcome back” on the login form.
- Added `© 2026 MediGenie` and a linked “Designed and developed by 31 IT Solutions” footer credit.
- Updated the hero badge to “Advanced Healthcare Platform.”
- Simplified the hero assistant preview into a three-message appointment conversation and removed dashboard-style statistic tiles.
- Expanded the landing FAQ to eight product-relevant questions.
- Improved public clinic-directory spacing, filter grouping, result-toolbar alignment, and clinic-card consistency.

## Pricing branch allowance

- Plan branch capacity remains authoritative in `plans.limits.branches`.
- `GET /api/plans/public` now returns `branch_limit`.
- Public pricing cards show “1 active branch,” “N active branches,” or “Unlimited active branches.”
- The Super Admin plan editor already exposes this as **Capacity limits → Active branches**.

## Doctor weekly availability UX

The schedule editor in `frontend/src/pages/clinicadmin/DoctorModulePages.jsx` now uses one card per weekday instead of a wide technical table.

Each working day exposes:

- available working blocks;
- appointment length;
- gap after each appointment;
- cross-branch travel time;
- optional daily appointment limit; and
- public online-booking availability.

Every setting includes contextual help. Closed days stay collapsed, and enabling a day creates a default `09:00–17:00` block.

## Multiple-break model

Breaks are represented as gaps between available working blocks. This avoids an artificial limit on the number of breaks.

Example:

- Block 1: `09:00–12:00`
- Block 2: `13:00–15:00`
- Block 3: `15:30–17:00`

The resulting unavailable breaks are `12:00–13:00` and `15:00–15:30`. Working blocks cannot overlap. Legacy `break_start_time` and `break_end_time` remain readable by the backend, but the current editor saves schema-v2 `periods` and clears the legacy break fields.

## Booking consistency

The following flows use the shared availability implementation in `routes/services_module_routes.py`:

- public slot search and online booking;
- clinic/staff slot search and manual booking;
- assistant-guided booking;
- staff appointment rescheduling;
- patient self-rescheduling; and
- confirmed follow-up conversion to an appointment.

The shared engine also subtracts partial/full-day leave, explicitly blocked time, booked appointments across branches, appointment buffers, cross-branch travel buffers, and daily limits.

## Verification

Focused Docker integration suites:

```bash
docker compose exec -T \
  -e REACT_APP_BACKEND_URL=http://backend:8001 \
  -e MONGO_URL=mongodb://mongo:27017 \
  -e DB_NAME=medigenie_local \
  backend pytest -q \
  tests/test_stabilization_phase3_availability.py \
  tests/test_stabilization_phase4_booking.py
```

Result: **5 passed**. Coverage includes multi-block round-trip persistence, identical public/internal slot results, break exclusion, online/manual booking rejection during breaks, staff-reschedule rejection during breaks, follow-up-conversion rejection during breaks, overlap rejection, leave/block subtraction, and cross-branch conflict/travel-buffer handling.

The broader legacy `test_iter24_phase2_qa.py` suite currently uses obsolete hardcoded credentials (`password123`) and fails during setup in the current seeded environment. This is test-fixture debt, not a scheduling failure.

## Docker development note

The Compose frontend copies source into its image and does not mount `frontend/src`. Source changes require rebuilding and recreating the frontend container. `frontend/.dockerignore` now excludes local dependencies and generated output to prevent locked Windows files from breaking builds.

```bash
docker compose build frontend
docker compose up -d --no-deps --force-recreate frontend
```
