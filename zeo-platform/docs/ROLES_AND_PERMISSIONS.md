# Roles and Permissions

MediGenie uses a granular Role-Based Access Control (RBAC) system. The permission logic is defined and enforced in `/app/backend/permissions.py`.

## Core Roles
1. `super_admin`: Platform owner. Has implicit access to all endpoints, bypassing granular checks unless explicitly impersonating.
2. `clinic_admin`: Manager of a specific tenant (`clinic_id`). Has access to most operational and configuration features within that clinic.
3. `doctor`: Clinical provider. Has access to patient medical records, encounters, treatment chains, and their own schedules.
4. `receptionist`: Front desk staff. Focuses on patient registration, appointment scheduling, check-ins, and billing.
5. `patient`: End user. Restricted strictly to their own data via their `patient_id`.

## Permission Resolution Logic
- **Default Permissions**: Each role has a hardcoded catalog set of default permission slugs (e.g., `appointments.check_in`, `encounters.edit`) in `permissions.py`, but as of 2026-07-02 **the DB `roles` collection is the actual source of truth** for any user with an explicit `user_roles` link — the hardcoded catalog is only a last-resort fallback for unlinked/legacy users.
- **Custom Roles**: Clinic Admins can create custom roles mapped to specific slugs and assign them to users.
- **Editable System Roles (added 2026-07-02)**: All system roles except `super_admin` can now be edited directly, not just cloned. This is tenant-safe by design:
  - A **Clinic Admin** editing a global system role (e.g. Doctor) auto-creates a **clinic-specific override** (`clinic_id` set, `overrides_global_role_id` pointing at the source template). Existing users in that clinic already assigned the role are automatically re-pointed onto the override. Other clinics are completely unaffected and keep the original default.
  - A **Super Admin** editing the same role updates the platform-wide default template directly (sets `permissions_customized: true` so future reseeds never overwrite it).
  - Deleting a clinic's own override "resets to default" — the global template reappears for that clinic.
  - The `super_admin` role itself can never be edited or deleted (hard-blocked in `update_role()`).
  - Editing a role only validates *newly added* permissions against the editor's own effective set (diff-based) — permissions already present on the role are grandfathered in, so a Clinic Admin can edit (e.g. remove a permission from) the Doctor role without personally holding every granular doctor-only permission themselves.
- **User Overrides**: Specific users can be granted or denied specific permission slugs on top of their role defaults.
- **Lockout self-healing (fixed 2026-07-03)**: `get_effective_permissions()` now falls back to slug-based role resolution (`resolve_role_doc_for_slug`) if a user's `user_roles` rows all reference a deleted/missing role document — previously this silently returned an empty permission set (a real lockout bug, found and fixed while stabilizing the pytest suite for Codex handover; see `CHANGELOG.md` "Session N+3").
- **Tenant Isolation**: In addition to permission slugs, almost all API routes enforce a `clinic_id` check. A user can only access records where `record.clinic_id == user.clinic_id`.
- **Super Admin Exception**: Super Admins do not have a `clinic_id` on their session. When accessing clinic data, they must pass `clinic_id` via query parameters and the system enforces this context.

## Route Protection (Backend)
- Dependencies like `Depends(require_permission("encounters.close"))` evaluate the token.
- `Depends(get_current_user)` provides the base token data, after which manual tenant checks are performed.

## Route Protection (Frontend)
- The `<Protected>` component in `App.js` wraps routes.
- It checks `user.role` against allowed roles, and optionally checks `useCan("slug")` to verify granular access before rendering the route.