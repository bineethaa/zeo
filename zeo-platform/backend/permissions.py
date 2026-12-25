"""MediGenie permission catalog, RBAC helpers and enforcement."""
from typing import Optional
from fastapi import HTTPException, Depends, Request
from db import db
from auth import get_current_user
from models import gen_id, utcnow

# ---------------- PERMISSION CATALOG ----------------
# (module, action, name, description, is_sensitive, scope: platform|clinic|both)
PERMISSION_CATALOG = [
    # Dashboard
    ("dashboard", "view", "View dashboard", "Access role-based dashboard", False, "both"),
    # Clinics (platform)
    ("clinics", "view", "View clinics", "List/view clinics on the platform", False, "platform"),
    ("clinics", "create", "Create clinic", "Onboard a new clinic", True, "platform"),
    ("clinics", "edit", "Edit clinic", "Update clinic settings", True, "platform"),
    ("clinics", "delete", "Soft-delete clinic", "Soft-delete a clinic", True, "platform"),
    ("clinics", "restore", "Restore clinic", "Restore a soft-deleted clinic", True, "platform"),
    ("clinics", "hard_delete", "Hard delete clinic", "Permanently delete a clinic (danger zone)", True, "platform"),
    ("clinics", "manage_notes", "Manage internal notes", "Add/view internal notes on clinics", False, "platform"),
    ("clinics", "view_subscription", "View clinic subscription", "View a clinic's subscription details", False, "platform"),
    ("clinics", "view_users", "View clinic users", "View users inside a clinic", False, "platform"),
    ("clinics", "view_reports", "View clinic reports", "View revenue/usage reports for a clinic", False, "platform"),
    ("clinics", "bulk_actions", "Bulk clinic actions", "Perform bulk suspend/disable/reactivate/restore/delete on clinics", True, "platform"),
    ("clinics", "export", "Export clinics", "Export clinic list as CSV", False, "platform"),
    # Users
    ("users", "view", "View users", "View user list", False, "both"),
    ("users", "create", "Create user", "Create a new user", True, "both"),
    ("users", "edit", "Edit user", "Edit user details", True, "both"),
    ("users", "deactivate", "Deactivate user", "Activate/deactivate users", True, "both"),
    ("users", "delete", "Delete user", "Soft delete a user", True, "both"),
    ("users", "restore", "Restore user", "Restore a soft-deleted user", True, "both"),
    ("users", "export", "Export users", "Download user list CSV", False, "both"),
    # Roles
    ("roles", "view", "View roles", "View roles list", False, "both"),
    ("roles", "create", "Create role", "Create new role", True, "both"),
    ("roles", "edit", "Edit role", "Edit role permissions", True, "both"),
    ("roles", "delete", "Delete role", "Delete a role", True, "both"),
    ("roles", "clone", "Clone role", "Clone role from template", False, "both"),
    # Doctors
    ("doctors", "view", "View doctors", "View doctors", False, "clinic"),
    ("doctors", "create", "Add doctor", "Add new doctor", False, "clinic"),
    ("doctors", "edit", "Edit doctor", "Edit doctor profile", False, "clinic"),
    ("doctors", "delete", "Remove doctor", "Remove doctor", True, "clinic"),
    ("doctors", "export", "Export doctors", "Download doctor list", False, "clinic"),
    # Staff
    ("staff", "view", "View staff", "View clinic staff", False, "clinic"),
    ("staff", "create", "Add staff", "Add staff member", False, "clinic"),
    ("staff", "edit", "Edit staff", "Edit staff", False, "clinic"),
    ("staff", "delete", "Remove staff", "Remove staff", True, "clinic"),
    ("staff", "view_financial", "View staff financial data", "Reveal protected staff financial data", True, "clinic"),
    ("staff", "manage_financial", "Manage staff financial data", "Edit protected staff financial data", True, "clinic"),
    ("staff", "manage_documents", "Manage employment documents", "Upload/download protected employment documents", True, "clinic"),
    # Patients
    ("patients", "view", "View patients", "View patient list", False, "clinic"),
    ("patients", "create", "Add patient", "Register new patient", False, "clinic"),
    ("patients", "edit", "Edit patient", "Edit patient record", False, "clinic"),
    ("patients", "delete", "Delete patient", "Soft delete patient", True, "clinic"),
    ("patients", "restore", "Restore patient", "Restore deleted patient", True, "clinic"),
    ("patients", "view_medical_history", "View medical history", "Access full patient history", True, "clinic"),
    ("patients", "view_documents", "View patient documents", "Access uploaded documents", True, "clinic"),
    ("patients", "export", "Export patients", "Download patient list CSV", True, "clinic"),

    ("patients", "view_details", "View patient details", "View patient details", False, "clinic"),
    ("patients", "view_clinical_summary", "View clinical summary", "View clinical summary", True, "clinic"),
    ("patients", "upload_documents", "Upload patient documents", "Upload patient documents", False, "clinic"),
    ("patients", "delete_documents", "Delete patient documents", "Delete patient documents", True, "clinic"),
    ("patients", "view_timeline", "View patient timeline", "View patient timeline", False, "clinic"),
    ("patients", "view_notes", "View patient notes", "View patient notes", False, "clinic"),
    ("patients", "add_notes", "Add patient notes", "Add patient notes", False, "clinic"),
    ("patients", "view_internal_notes", "View internal notes", "View internal notes", True, "clinic"),
    ("patients", "view_billing", "View patient billing", "View patient billing", False, "clinic"),
    ("patients", "view_communications", "View communications", "View communications", False, "clinic"),
    ("patients", "print_summary", "Print patient summary", "Print patient summary", False, "clinic"),
    ("patients", "add_appointment", "Add appointment", "Add appointment", False, "clinic"),
    ("patients", "add_followup", "Add follow-up", "Add follow-up", False, "clinic"),
    ("patients", "start_encounter", "Start encounter", "Start encounter", False, "clinic"),
    ("patients", "add_vitals", "Add vitals", "Add vitals", False, "clinic"),
    ("patients", "add_payment", "Add payment", "Add payment", False, "clinic"),
    ("patients", "create_invoice", "Create invoice", "Create invoice", False, "clinic"),
    ("patient_portal", "view_profile", "View profile", "View profile", False, "clinic"),
    ("patient_portal", "edit_profile", "Edit profile", "Edit profile", False, "clinic"),
    ("patient_portal", "view_appointments", "View appointments", "View appointments", False, "clinic"),
    ("patient_portal", "book_appointment", "Book appointment", "Book appointment", False, "clinic"),
    ("patient_portal", "cancel_appointment", "Cancel appointment", "Cancel appointment", False, "clinic"),
    ("patient_portal", "reschedule_appointment", "Reschedule appointment", "Reschedule appointment", False, "clinic"),
    ("patient_portal", "view_followups", "View follow-ups", "View follow-ups", False, "clinic"),
    ("patient_portal", "request_followup", "Request follow-up", "Request follow-up", False, "clinic"),
    ("patient_portal", "view_prescriptions", "View prescriptions", "View prescriptions", False, "clinic"),
    ("patient_portal", "view_encounter_summaries", "View encounter summaries", "View encounter summaries", False, "clinic"),
    ("patient_portal", "view_documents", "View documents", "View documents", False, "clinic"),
    ("patient_portal", "download_documents", "Download documents", "Download documents", False, "clinic"),
    ("patient_portal", "view_invoices", "View invoices", "View invoices", False, "clinic"),
    ("patient_portal", "download_receipts", "Download receipts", "Download receipts", False, "clinic"),
    ("vitals", "view", "View vitals", "View vitals", False, "clinic"),
    # Services
    ("services", "view", "View services", "View clinic services", False, "clinic"),
    ("services", "create", "Add service", "Create service", False, "clinic"),
    ("services", "edit", "Edit service", "Edit service", False, "clinic"),
    ("services", "delete", "Remove service", "Disable service", False, "clinic"),
    # Appointments
    ("appointments", "view", "View appointments", "View appointment calendar", False, "clinic"),
    ("appointments", "create", "Book appointment", "Create new appointment", False, "clinic"),
    ("appointments", "edit", "Edit appointment", "Modify appointment", False, "clinic"),
    ("appointments", "cancel", "Cancel appointment", "Cancel appointment", False, "clinic"),
    ("appointments", "reschedule", "Reschedule", "Reschedule appointment", False, "clinic"),
    ("appointments", "check_in", "Check in patient", "Mark patient checked-in", False, "clinic"),
    ("appointments", "export", "Export appointments", "Download appointments CSV", False, "clinic"),
    # Encounters
    ("encounters", "view", "View encounters", "View clinical encounters", False, "clinic"),
    ("encounters", "create", "Start encounter", "Begin clinical encounter", False, "clinic"),
    ("encounters", "edit", "Edit encounter", "Edit encounter notes/vitals/diagnosis", False, "clinic"),
    ("encounters", "delete", "Delete encounter", "Soft delete encounter", True, "clinic"),
    ("encounters", "view_internal_notes", "View internal notes", "View doctor-only notes", True, "clinic"),
    # Treatment chains
    ("chains", "view", "View treatment chains", "View chains", False, "clinic"),
    ("chains", "create", "Create chain", "Create treatment chain", False, "clinic"),
    ("chains", "edit", "Close/reopen chain", "Manage treatment chain", False, "clinic"),
    # Prescriptions
    ("prescriptions", "view", "View prescriptions", "View prescriptions", False, "clinic"),
    ("prescriptions", "create", "Create prescription", "Create prescription", False, "clinic"),
    ("prescriptions", "edit", "Edit prescription", "Edit prescription", False, "clinic"),
    ("prescriptions", "delete", "Delete prescription", "Soft delete prescription", True, "clinic"),
    # Follow-ups
    ("followups", "view", "View follow-ups", "View follow-ups", False, "clinic"),
    ("followups", "create", "Create follow-up", "Schedule follow-up", False, "clinic"),
    ("followups", "edit", "Edit follow-up", "Edit follow-up", False, "clinic"),
    # Billing
    ("billing", "view", "View invoices", "View invoices", False, "clinic"),
    ("billing", "create_invoice", "Create invoice", "Create invoice", False, "clinic"),
    ("billing", "edit_invoice", "Edit invoice", "Edit invoice", True, "clinic"),
    ("billing", "delete_invoice", "Delete invoice", "Soft delete invoice", True, "clinic"),
    ("billing", "collect_payment", "Collect payment", "Record payments", False, "clinic"),
    ("billing", "refund", "Refund", "Issue refunds", True, "clinic"),
    ("billing", "export", "Export billing", "Download invoices CSV", True, "clinic"),
    # Reports
    ("reports", "view", "View reports", "View reports dashboards", False, "both"),
    ("reports", "export", "Export reports", "Export reports", True, "both"),
    # Settings
    ("settings", "view", "View settings", "View settings", False, "both"),
    ("settings", "edit", "Edit settings", "Modify settings", True, "both"),
    # Assistant
    ("assistant", "use", "Use MediGenie", "Chat with MediGenie", False, "both"),
    ("assistant", "create_records", "Allow assistant write actions", "Let assistant create records on your behalf", True, "both"),
    # Impersonation
    ("impersonation", "start", "Start impersonation", "Impersonate clinic admin", True, "platform"),
    ("impersonation", "stop", "Stop impersonation", "Exit impersonation", False, "platform"),
    # Audit
    ("audit_logs", "view", "View audit logs", "Access platform/clinic audit logs", True, "both"),
    # CMS (platform)
    ("cms", "view", "View CMS", "View CMS content", False, "platform"),
    ("cms", "edit", "Edit CMS", "Edit landing CMS", True, "platform"),
    # Subscriptions
    ("subscriptions", "view", "View subscriptions", "View subscription plans", False, "platform"),
    ("subscriptions", "edit", "Edit subscriptions", "Manage plans", True, "platform"),
    ("subscriptions", "change_plan", "Change clinic plan", "Move a clinic to a different plan", True, "platform"),
    ("subscriptions", "suspend", "Suspend clinic", "Suspend a clinic subscription", True, "platform"),
    ("subscriptions", "disable", "Disable clinic", "Disable clinic entirely", True, "platform"),
    ("subscriptions", "reactivate", "Reactivate clinic", "Reactivate suspended/disabled clinic", True, "platform"),
    ("subscriptions", "cancel", "Cancel subscription", "Cancel a clinic subscription", True, "platform"),
    ("subscriptions", "extend_trial", "Extend / end trial", "Extend or end a trial", True, "platform"),
    # Pricing plans
    ("plans", "view", "View pricing plans", "View pricing plans", False, "platform"),
    ("plans", "create", "Create pricing plan", "Create a new pricing plan", True, "platform"),
    ("plans", "edit", "Edit pricing plan", "Edit pricing plan", True, "platform"),
    ("plans", "delete", "Delete pricing plan", "Delete a pricing plan", True, "platform"),
    ("plans", "archive", "Archive pricing plan", "Archive a plan", True, "platform"),
    ("plans", "clone", "Clone pricing plan", "Clone a plan", False, "platform"),
    ("plans", "manage_features", "Manage plan features", "Toggle plan features", True, "platform"),
    ("plans", "manage_ai", "Manage AI access", "Manage chatbot/LLM gating", True, "platform"),
    ("plans", "manage_trial", "Manage trial settings", "Configure trial behaviour", True, "platform"),
    # AI settings & usage
    ("ai_settings", "view", "View AI settings", "View AI/LLM configuration", False, "platform"),
    ("ai_settings", "edit", "Edit AI settings", "Override clinic AI settings", True, "platform"),
    ("ai_usage", "view", "View AI usage", "View AI usage dashboard", False, "platform"),
    ("ai_usage", "export", "Export AI usage", "Export AI usage logs", True, "platform"),
    
    # Clinic Website (Clinic Admin)
    ("clinic_website", "view", "View website CMS", "View clinic website CMS", False, "clinic"),
    ("clinic_website", "enable", "Enable website", "Enable clinic website", True, "clinic"),
    ("clinic_website", "edit", "Edit website settings", "Edit website settings", True, "clinic"),
    ("clinic_website", "publish", "Publish website", "Publish clinic website", True, "clinic"),
    ("clinic_website", "unpublish", "Unpublish website", "Unpublish clinic website", True, "clinic"),
    ("clinic_website", "theme_edit", "Edit theme", "Edit website theme", True, "clinic"),
    ("clinic_website", "pages_view", "View pages", "View website pages", False, "clinic"),
    ("clinic_website", "pages_create", "Create pages", "Create website pages", True, "clinic"),
    ("clinic_website", "pages_edit", "Edit pages", "Edit website pages", True, "clinic"),
    ("clinic_website", "pages_delete", "Delete pages", "Delete website pages", True, "clinic"),
    ("clinic_website", "media_upload", "Upload media", "Upload website media", True, "clinic"),
    ("clinic_website", "media_delete", "Delete media", "Delete website media", True, "clinic"),
    ("clinic_website", "gallery_manage", "Manage gallery", "Manage website gallery", True, "clinic"),
    ("clinic_website", "faq_manage", "Manage FAQs", "Manage website FAQs", True, "clinic"),
    ("clinic_website", "testimonials_manage", "Manage testimonials", "Manage website testimonials", True, "clinic"),
    ("clinic_website", "seo_manage", "Manage SEO", "Manage website SEO", True, "clinic"),
    ("clinic_website", "preview", "Preview website", "Preview clinic website", False, "clinic"),
    ("clinic_website", "custom_domain_manage_placeholder", "Manage custom domain", "Manage custom domain placeholder", True, "clinic"),

    # Platform Website Control (Super Admin)
    ("platform_clinic_website", "view_all", "View all clinic websites", "View all clinic websites", False, "platform"),
    ("platform_clinic_website", "enable_for_clinic", "Enable for clinic", "Force enable website for a clinic", True, "platform"),
    ("platform_clinic_website", "disable_for_clinic", "Disable for clinic", "Force disable website for a clinic", True, "platform"),
    ("platform_clinic_website", "manage_feature_access", "Manage feature access", "Manage website feature access", True, "platform"),

    # Platform integrations (Super Admin)
    ("platform_integrations", "view", "View platform integrations", "View Super Admin integration settings", False, "platform"),
    ("platform_integrations", "create", "Create platform integration", "Create Super Admin integration", True, "platform"),
    ("platform_integrations", "edit", "Edit platform integration", "Edit Super Admin integration", True, "platform"),
    ("platform_integrations", "delete", "Delete platform integration", "Delete Super Admin integration", True, "platform"),
    ("platform_integrations", "test", "Test platform integration", "Run a test on a Super Admin integration", False, "platform"),
    # Clinic integrations (Clinic Admin)
    ("clinic_integrations", "view", "View clinic integrations", "View clinic integration settings", False, "clinic"),
    ("clinic_integrations", "create", "Create clinic integration", "Create clinic integration", True, "clinic"),
    ("clinic_integrations", "edit", "Edit clinic integration", "Edit clinic integration", True, "clinic"),
    ("clinic_integrations", "delete", "Delete clinic integration", "Delete clinic integration", True, "clinic"),
    ("clinic_integrations", "test", "Test clinic integration", "Run a test on a clinic integration", False, "clinic"),
    # Appointments (extended for Phase 1)
    ("appointments", "delete", "Delete appointment", "Soft-delete an appointment", True, "clinic"),
    ("appointments", "view_calendar", "View appointment calendar", "Access calendar widgets/pages", False, "clinic"),
    ("appointments", "view_all_clinic", "View all clinic appointments", "See appointments across all doctors", False, "clinic"),
    ("appointments", "view_own", "View own appointments", "See appointments for self", False, "clinic"),
    ("appointments", "view_assigned", "View assigned appointments", "See appointments assigned to me", False, "clinic"),
    ("appointments", "bulk_actions", "Bulk appointment actions", "Bulk cancel/reschedule/export", True, "clinic"),
    # Doctors (extended)
    ("doctors", "restore", "Restore doctor", "Restore soft-deleted doctor", True, "clinic"),
    ("doctors", "activate", "Activate doctor", "Activate a doctor", True, "clinic"),
    ("doctors", "deactivate", "Deactivate doctor", "Deactivate a doctor", True, "clinic"),
    ("doctors", "upload_image", "Upload doctor image", "Upload/change doctor profile picture", False, "clinic"),
    ("doctors", "view_details", "View doctor details", "Access doctor detail page", False, "clinic"),
    ("doctors", "view_revenue", "View doctor revenue", "View revenue generated by a doctor", True, "clinic"),
    ("doctors", "view_calendar", "View doctor calendar", "View a doctor's calendar", False, "clinic"),
    ("doctors", "manage_schedule", "Manage doctor schedule", "Edit weekly schedule", True, "clinic"),
    ("doctors", "manage_leave", "Manage doctor leave", "Add/edit/remove leaves", True, "clinic"),
    ("doctors", "manage_blocked_slots", "Manage blocked slots", "Add/remove blocked time slots", True, "clinic"),
    ("doctors", "assign_services", "Assign services to doctor", "Link doctors to services", True, "clinic"),
    ("doctors", "bulk_actions", "Bulk doctor actions", "Bulk activate/deactivate/assign", True, "clinic"),
    # Doctor schedules
    ("doctor_schedules", "view", "View schedules", "View doctor weekly schedules", False, "clinic"),
    ("doctor_schedules", "create", "Create schedule", "Create weekly schedule", True, "clinic"),
    ("doctor_schedules", "edit", "Edit schedule", "Edit weekly schedule", True, "clinic"),
    ("doctor_schedules", "delete", "Delete schedule", "Delete weekly schedule", True, "clinic"),
    # Doctor leaves
    ("doctor_leaves", "view", "View leaves", "View doctor leaves", False, "clinic"),
    ("doctor_leaves", "create", "Create leave", "Add a leave", True, "clinic"),
    ("doctor_leaves", "edit", "Edit leave", "Edit a leave", True, "clinic"),
    ("doctor_leaves", "delete", "Delete leave", "Cancel a leave", True, "clinic"),
    # Doctor-services
    ("doctor_services", "view", "View doctor-services", "View doctor-service assignments", False, "clinic"),
    ("doctor_services", "assign", "Assign doctor-service", "Link a doctor to a service", True, "clinic"),
    ("doctor_services", "edit", "Edit doctor-service", "Override fee/duration for doctor-service", True, "clinic"),
    ("doctor_services", "remove", "Remove doctor-service", "Remove a doctor from a service", True, "clinic"),
    # Services (extended)
    ("services", "restore", "Restore service", "Restore soft-deleted service", True, "clinic"),
    ("services", "activate", "Activate service", "Activate a service", True, "clinic"),
    ("services", "deactivate", "Deactivate service", "Deactivate a service", True, "clinic"),
    ("services", "assign_doctors", "Assign doctors to service", "Link services to doctors", True, "clinic"),
    ("services", "manage_pricing", "Manage service pricing", "Update service price/tax", True, "clinic"),
    ("services", "manage_duration", "Manage service duration", "Update service duration", True, "clinic"),
    ("services", "manage_booking_rules", "Manage booking rules", "Edit booking rules per service", True, "clinic"),
    ("services", "view_revenue", "View service revenue", "View revenue generated per service", True, "clinic"),
    ("services", "export", "Export services", "Export services as CSV", False, "clinic"),
    ("services", "bulk_actions", "Bulk service actions", "Bulk activate/assign/export", True, "clinic"),
    # Follow-ups (extended)
    ("followups", "delete", "Delete follow-up", "Soft-delete a follow-up", True, "clinic"),
    ("followups", "restore", "Restore follow-up", "Restore soft-deleted follow-up", True, "clinic"),
    ("followups", "assign_staff", "Assign staff to follow-up", "Assign a staff member to a follow-up", True, "clinic"),
    ("followups", "contact_patient", "Contact patient", "Log contact attempts on a follow-up", False, "clinic"),
    ("followups", "convert_to_appointment", "Convert follow-up to appointment", "Convert a follow-up into a real appointment", True, "clinic"),
    ("followups", "mark_completed", "Mark follow-up completed", "Mark a follow-up as completed", True, "clinic"),
    ("followups", "mark_missed", "Mark follow-up missed", "Mark a follow-up as missed", True, "clinic"),
    ("followups", "cancel", "Cancel follow-up", "Cancel a follow-up", True, "clinic"),
    ("followups", "view_reports", "View follow-up reports", "Access follow-up analytics", False, "clinic"),
    ("followups", "export", "Export follow-ups", "Export follow-ups as CSV", False, "clinic"),
    ("followups", "bulk_actions", "Bulk follow-up actions", "Bulk mark/contact/convert", True, "clinic"),
    # Follow-up contacts
    ("followup_contacts", "view", "View contact attempts", "View follow-up contact attempts", False, "clinic"),
    ("followup_contacts", "create", "Add contact attempt", "Log a contact attempt", False, "clinic"),
    ("followup_contacts", "edit", "Edit contact attempt", "Edit a contact attempt", False, "clinic"),
    ("followup_contacts", "delete", "Delete contact attempt", "Delete a contact attempt", True, "clinic"),
    # Dashboard
    ("dashboard", "view_revenue", "View revenue on dashboard", "Show revenue cards on dashboard", True, "clinic"),
    ("dashboard", "view_calendar", "View calendar on dashboard", "Show appointment calendar on dashboard", False, "clinic"),
    # Reports (clinic-side)
    ("reports", "revenue", "View revenue reports", "View revenue reports", True, "clinic"),
    ("reports", "appointments", "View appointment reports", "View appointment reports", False, "clinic"),
    ("reports", "services", "View service reports", "View service reports", False, "clinic"),
    ("reports", "doctors", "View doctor reports", "View doctor reports", False, "clinic"),
    ("reports", "followups", "View follow-up reports", "View follow-up reports", False, "clinic"),
    # Encounters (extended)
    ("encounters", "close", "Close encounter", "Close/complete an encounter", True, "clinic"),
    ("encounters", "amend", "Amend closed encounter", "Append an audited amendment without rewriting the closed record", True, "clinic"),
    ("encounters", "view_active", "View active encounters", "View list of active encounters", False, "clinic"),
    ("encounters", "view_all_clinic", "View all clinic encounters", "View all clinic encounters", False, "clinic"),
    ("encounters", "view_own", "View own encounters", "View own encounters", False, "clinic"),
    ("encounters", "view_assigned", "View assigned encounters", "View assigned encounters", False, "clinic"),
    ("encounters", "view_clinical_notes", "View clinical notes", "View clinical notes", True, "clinic"),
    ("encounters", "open", "Open encounter", "Open encounter", False, "clinic"),
    ("encounters", "add_notes", "Add notes", "Add notes", False, "clinic"),
    ("encounters", "add_vitals", "Add vitals", "Add vitals", False, "clinic"),
    ("encounters", "add_prescription", "Add prescription", "Add prescription", False, "clinic"),
    ("encounters", "add_followup", "Add follow-up", "Add follow-up", False, "clinic"),
    ("encounters", "cancel", "Cancel encounter", "Cancel encounter", False, "clinic"),
    ("encounters", "link_treatment_chain", "Link treatment chain", "Link treatment chain", False, "clinic"),
    ("encounters", "view_billing_status", "View billing status", "View billing status", False, "clinic"),
    ("encounters", "export", "Export encounters", "Export encounters", False, "clinic"),
    ("chains", "close", "Close chain", "Close chain", False, "clinic"),
    ("chains", "link_encounter", "Link encounter", "Link encounter", False, "clinic"),
    ("appointments", "mark_no_show", "Mark no show", "Mark no show", False, "clinic"),
    ("appointments", "view_queue", "View queue", "View queue", False, "clinic"),
    ("platform_encounters", "view_by_clinic", "View encounters by clinic", "View platform encounters by clinic filter", False, "platform"),
    ("platform_encounters", "view_clinical_details", "View clinical details globally", "View platform clinical details", True, "platform"),
    ("platform_encounters", "export", "Export platform encounters", "Export platform encounters", True, "platform"),
    ("reception", "view_queue", "View reception queue", "View reception queue", False, "clinic"),
    ("reception", "checkin", "Check-in from reception", "Check-in from reception", False, "clinic"),
    ("reception", "view_encounter_summary", "View encounter summary", "View encounter summary", False, "clinic"),
    ("reception", "create_invoice", "Create invoice", "Create invoice", False, "clinic"),
    ("reception", "collect_payment", "Collect payment", "Collect payment", False, "clinic"),
]


def all_permission_slugs() -> list[str]:
    return [f"{m}.{a}" for (m, a, *_rest) in PERMISSION_CATALOG]


def sensitive_slugs() -> set:
    return {f"{m}.{a}" for (m, a, _n, _d, sensitive, _s) in PERMISSION_CATALOG if sensitive}


def permission_meta(slug: str) -> Optional[dict]:
    m, a = slug.split(".", 1)
    for (mod, act, name, desc, sens, scope) in PERMISSION_CATALOG:
        if mod == m and act == a:
            return {"slug": slug, "module": mod, "action": act, "name": name, "description": desc, "is_sensitive": sens, "scope": scope}
    return None


# ---------------- DEFAULT ROLE TEMPLATES ----------------
DEFAULT_ROLE_PERMISSIONS = {
    "super_admin": "*",  # all
    "platform_support": [
        "dashboard.view", "clinics.view", "users.view", "users.edit",
        "audit_logs.view", "impersonation.start", "impersonation.stop", "assistant.use",
        "subscriptions.view", "plans.view", "ai_usage.view",
    ],
    "platform_finance": [
        "dashboard.view", "clinics.view", "reports.view", "reports.export",
        "subscriptions.view", "subscriptions.edit", "subscriptions.change_plan",
        "plans.view", "plans.edit", "ai_usage.view", "ai_usage.export",
        "assistant.use",
    ],
    "clinic_admin": [
        "clinic_website.view", "clinic_website.enable", "clinic_website.edit", "clinic_website.publish",
        "clinic_website.unpublish", "clinic_website.theme_edit", "clinic_website.pages_view",
        "clinic_website.pages_create", "clinic_website.pages_edit", "clinic_website.pages_delete",
        "clinic_website.media_upload", "clinic_website.media_delete", "clinic_website.gallery_manage",
        "clinic_website.faq_manage", "clinic_website.testimonials_manage", "clinic_website.seo_manage",
        "clinic_website.preview", "clinic_website.custom_domain_manage_placeholder",
        "dashboard.view", "dashboard.view_revenue", "dashboard.view_calendar",
        "users.view", "users.create", "users.edit", "users.deactivate",
        "users.delete", "users.restore", "users.export",
        "roles.view", "roles.create", "roles.edit", "roles.delete", "roles.clone",
        "doctors.view", "doctors.create", "doctors.edit", "doctors.delete", "doctors.export",
        "doctors.restore", "doctors.activate", "doctors.deactivate", "doctors.upload_image",
        "doctors.view_details", "doctors.view_revenue", "doctors.view_calendar",
        "doctors.manage_schedule", "doctors.manage_leave", "doctors.manage_blocked_slots",
        "doctors.assign_services", "doctors.bulk_actions",
        "doctor_schedules.view", "doctor_schedules.create", "doctor_schedules.edit", "doctor_schedules.delete",
        "doctor_leaves.view", "doctor_leaves.create", "doctor_leaves.edit", "doctor_leaves.delete",
        "doctor_services.view", "doctor_services.assign", "doctor_services.edit", "doctor_services.remove",
        "staff.view", "staff.create", "staff.edit", "staff.delete", "staff.view_financial", "staff.manage_financial", "staff.manage_documents",
        "patients.view", "patients.create", "patients.edit", "patients.delete", "patients.restore",
        "patients.view_medical_history", "patients.view_documents", "patients.export",

        "patients.view_details", "patients.view_clinical_summary", "patients.upload_documents",
        "patients.delete_documents", "patients.view_timeline", "patients.view_notes", "patients.add_notes",
        "patients.view_internal_notes", "patients.view_billing", "patients.view_communications",
        "patients.print_summary", "patients.add_appointment", "patients.add_followup", "patients.start_encounter",
        "patients.add_vitals", "patients.add_payment", "patients.create_invoice", "vitals.view",
        "services.view", "services.create", "services.edit", "services.delete",
        "services.restore", "services.activate", "services.deactivate", "services.assign_doctors",
        "services.manage_pricing", "services.manage_duration", "services.manage_booking_rules",
        "services.view_revenue", "services.export", "services.bulk_actions",
        "appointments.view", "appointments.create", "appointments.edit", "appointments.cancel",
        "appointments.reschedule", "appointments.check_in", "appointments.export",
        "appointments.delete", "appointments.view_calendar", "appointments.view_all_clinic",
        "appointments.bulk_actions",
        "encounters.view", "encounters.view_internal_notes", "encounters.create",
        "encounters.edit", "encounters.close", "encounters.amend", "encounters.view_active",
        "chains.view",
        "prescriptions.view",
        "followups.view", "followups.create", "followups.edit", "followups.delete", "followups.restore",
        "followups.assign_staff", "followups.contact_patient", "followups.convert_to_appointment",
        "followups.mark_completed", "followups.mark_missed", "followups.cancel",
        "followups.view_reports", "followups.export", "followups.bulk_actions",
        "followup_contacts.view", "followup_contacts.create", "followup_contacts.edit", "followup_contacts.delete",
        "billing.view", "billing.create_invoice", "billing.edit_invoice", "billing.collect_payment",
        "billing.refund", "billing.export",
        "reports.view", "reports.export", "reports.revenue", "reports.appointments",
        "reports.services", "reports.doctors", "reports.followups",
        "settings.view", "settings.edit",
        "assistant.use", "assistant.create_records",
        "audit_logs.view",
        "clinic_integrations.view", "clinic_integrations.create",
        "clinic_integrations.edit", "clinic_integrations.delete",
        "clinic_integrations.test",
        "subscriptions.view", "subscriptions.change_plan", "plans.view",
    ],
    "doctor": [
        "dashboard.view", "dashboard.view_calendar",
        "patients.view", "patients.view_medical_history",

        "patients.view_details", "patients.view_clinical_summary", "patients.view_documents", "patients.upload_documents",
        "patients.view_timeline", "patients.view_notes", "patients.add_notes", "patients.view_internal_notes",
        "patients.print_summary", "patients.add_appointment", "patients.add_followup", "patients.start_encounter",
        "patients.add_vitals", "vitals.view",
        "appointments.view", "appointments.create", "appointments.check_in", "appointments.view_own",
        "appointments.reschedule",
        "appointments.view_calendar",
        "doctors.view_calendar",
        "encounters.view", "encounters.create", "encounters.edit", "encounters.view_internal_notes",
        "encounters.close", "encounters.view_active", "encounters.view_own", "encounters.view_assigned",
        "encounters.view_clinical_notes", "encounters.open", "encounters.add_notes", "encounters.add_vitals",
        "encounters.add_prescription", "encounters.add_followup", "encounters.link_treatment_chain",
        "chains.view", "chains.create", "chains.edit", "chains.link_encounter",
        "prescriptions.view", "prescriptions.create", "prescriptions.edit",
        "followups.view", "followups.create", "followups.contact_patient",
        "followups.convert_to_appointment", "followups.mark_completed",
        "followup_contacts.view", "followup_contacts.create",
        "billing.view", "billing.create_invoice", "billing.collect_payment", "billing.refund",
        "assistant.use",
    ],
    "receptionist": [
        "dashboard.view", "dashboard.view_calendar",
        "patients.view", "patients.create", "patients.edit",

        "patients.view_details", "patients.view_timeline", "patients.view_notes", "patients.add_notes",
        "patients.view_documents", "patients.upload_documents",
        "patients.add_appointment", "patients.add_followup", "patients.add_payment",
        "appointments.view", "appointments.create", "appointments.edit", "appointments.cancel",
        "appointments.reschedule", "appointments.check_in", "appointments.mark_no_show", "appointments.view_queue",
        "appointments.view_calendar", "appointments.view_all_clinic",
        "reception.view_queue", "reception.checkin", "reception.view_encounter_summary",
        "encounters.view",
        "reception.create_invoice", "reception.collect_payment",
        "doctors.view", "doctors.view_calendar",
        "services.view",
        "followups.view", "followups.create", "followups.contact_patient",
        "followups.convert_to_appointment", "followups.mark_completed",
        "followups.mark_missed", "followups.assign_staff",
        "followup_contacts.view", "followup_contacts.create", "followup_contacts.edit",
        "billing.view", "billing.create_invoice", "billing.collect_payment", "billing.refund",
        "assistant.use",
    ],
    "nurse": [
        "dashboard.view", "patients.view", "appointments.view",
        "appointments.check_in", "encounters.view", "assistant.use",
    ],
    "billing_staff": [
        "dashboard.view", "patients.view",
        "billing.view", "billing.create_invoice", "billing.edit_invoice",
        "billing.collect_payment", "billing.export",
        "reports.view", "assistant.use",
    ],
    "lab_staff": [
        "dashboard.view", "patients.view", "appointments.view", "assistant.use",
    ],
    "support_staff": [
        "dashboard.view", "patients.view", "appointments.view", "followups.view", "assistant.use",
    ],
    "patient": [
        "dashboard.view", "appointments.view", "prescriptions.view",
        "billing.view", "assistant.use",

        "patient_portal.view_profile", "patient_portal.edit_profile", "patient_portal.view_appointments",
        "patient_portal.book_appointment", "patient_portal.cancel_appointment", "patient_portal.reschedule_appointment",
        "patient_portal.view_followups", "patient_portal.request_followup", "patient_portal.view_prescriptions",
        "patient_portal.view_encounter_summaries", "patient_portal.view_documents", "patient_portal.download_documents",
        "patient_portal.view_invoices", "patient_portal.download_receipts",
    ],
}


SYSTEM_ROLES = set(DEFAULT_ROLE_PERMISSIONS.keys())


def default_permissions_for(role_slug: str) -> list[str]:
    p = DEFAULT_ROLE_PERMISSIONS.get(role_slug, [])
    if p == "*":
        return all_permission_slugs()
    return list(p)


async def resolve_role_doc_for_slug(role_slug: str, clinic_id: Optional[str]) -> Optional[dict]:
    """Resolve the effective role document for a legacy `role` slug.
    Prefers a clinic-specific customized override (if the clinic has edited
    this system role) over the global default template.
    """
    role_doc = None
    if clinic_id:
        role_doc = await db.roles.find_one(
            {"clinic_id": clinic_id, "slug": role_slug, "status": {"$ne": "deleted"}}, {"_id": 0}
        )
    if not role_doc:
        role_doc = await db.roles.find_one(
            {"clinic_id": None, "slug": role_slug, "is_system_role": True, "status": {"$ne": "deleted"}}, {"_id": 0}
        )
    return role_doc


async def ensure_default_role_assignment(
    user_id: str,
    role_slug: str,
    clinic_id: Optional[str],
    assigned_by: str = "system",
) -> str:
    """Create the canonical role template/link required by a newly-created user.

    Account creation must not rely on the legacy ``users.role`` field alone:
    explicit ``user_roles`` rows are the RBAC source of truth.  This helper is
    deliberately idempotent so registration/admin endpoints can safely use it
    during retries and fresh installations where role templates have not yet
    been seeded.
    """
    role = await resolve_role_doc_for_slug(role_slug, clinic_id)
    if not role:
        role_id = gen_id("role")
        role = {
            "role_id": role_id,
            "clinic_id": None,
            "name": role_slug.replace("_", " ").title(),
            "slug": role_slug,
            "description": f"System role: {role_slug}",
            "role_type": "platform" if role_slug.startswith("platform_") or role_slug == "super_admin" else "clinic",
            "is_system_role": True,
            "is_default": True,
            "permissions": default_permissions_for(role_slug),
            "status": "active",
            "created_by": "system",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await db.roles.insert_one(role.copy())
    role_id = role["role_id"]
    existing = await db.user_roles.find_one({"user_id": user_id, "role_id": role_id})
    if not existing:
        await db.user_roles.insert_one({
            "user_role_id": gen_id("ur"),
            "user_id": user_id,
            "role_id": role_id,
            "clinic_id": clinic_id,
            "assigned_by": assigned_by,
            "created_at": utcnow(),
        })
    if clinic_id:
        branch = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "organization_id": 1})
        await db.user_clinic_memberships.update_one(
            {"user_id": user_id, "clinic_id": clinic_id},
            {"$setOnInsert": {"membership_id": gen_id("mem"), "created_at": utcnow(), "is_primary": True},
             "$set": {"user_id": user_id, "clinic_id": clinic_id, "branch_id": clinic_id,
                      "organization_id": (branch or {}).get("organization_id"),
                      "legacy_role_slug": role_slug, "status": "active"},
             "$addToSet": {"role_ids": role_id}},
            upsert=True,
        )
    return role_id


# ---------------- EFFECTIVE PERMISSIONS ----------------
async def get_effective_permissions(user: dict) -> set:
    """Compute the union of permissions from all roles + overrides for this user.

    Source of truth is always the DB `roles` collection (so admin edits to a
    system role — including clinic-specific overrides — take effect
    immediately). The hardcoded `DEFAULT_ROLE_PERMISSIONS` catalog is only
    used as a last-resort safety net if no matching role document exists at
    all (e.g. brand-new install before seeding).
    """
    # Super admin shortcut — always full
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        return set(all_permission_slugs())
    user_id = user["user_id"]
    clinic_id = user.get("clinic_id")
    perms = set()
    # Explicit role assignments (source of truth when present)
    ur_rows = await db.user_roles.find(
        {"user_id": user_id, "$or": [{"clinic_id": clinic_id}, {"clinic_id": None}]},
        {"_id": 0},
    ).to_list(50)
    role_ids = [ur["role_id"] for ur in ur_rows]
    if role_ids:
        roles = await db.roles.find(
            {"role_id": {"$in": role_ids}, "status": {"$ne": "deleted"}}, {"_id": 0}
        ).to_list(len(role_ids))
        for role in roles:
            for slug in role.get("permissions", []):
                perms.add(slug)
        if not roles:
            # All of this user's user_roles rows point to deleted/missing role
            # docs (e.g. a stale row left behind by a reset-to-default or
            # role-delete flow). Self-heal the same way the "no rows at all"
            # branch below does, instead of silently returning zero
            # permissions and locking the user out.
            role_doc = await resolve_role_doc_for_slug(user.get("role", ""), clinic_id)
            if role_doc:
                perms.update(role_doc.get("permissions", []))
            else:
                perms.update(default_permissions_for(user.get("role", "")))
    else:
        # No explicit UserRole link yet — resolve dynamically by legacy role
        # slug, preferring a clinic-specific override so unlinked/legacy
        # users still respect admin customizations instead of frozen
        # hardcoded defaults.
        role_doc = await resolve_role_doc_for_slug(user.get("role", ""), clinic_id)
        if role_doc:
            perms.update(role_doc.get("permissions", []))
        else:
            perms.update(default_permissions_for(user.get("role", "")))
    # User-level overrides
    async for ov in db.user_perm_overrides.find({"user_id": user_id}, {"_id": 0}):
        if ov.get("allowed"):
            perms.add(ov["slug"])
        else:
            perms.discard(ov["slug"])
    return perms


async def has_permission(user: dict, slug: str) -> bool:
    eff = await get_effective_permissions(user)
    return slug in eff


def require_permission(*slugs: str):
    """Dependency factory — requires user to have ANY of the given slugs."""
    async def checker(user: dict = Depends(get_current_user)):
        impersonation_blocked = {
            "users.create", "users.edit", "users.deactivate", "users.delete", "users.restore",
            "roles.create", "roles.edit", "roles.delete", "roles.clone",
            "clinic_integrations.create", "clinic_integrations.edit",
            "clinic_integrations.delete", "clinic_integrations.test",
            "billing.refund", "subscriptions.edit", "subscriptions.change_plan",
        }
        if user.get("_impersonated_by") and any(slug in impersonation_blocked for slug in slugs):
            raise HTTPException(
                status_code=403,
                detail="This security-sensitive action is unavailable during support impersonation",
            )
        eff = await get_effective_permissions(user)
        if not any(s in eff for s in slugs):
            raise HTTPException(status_code=403, detail=f"Missing permission: {' or '.join(slugs)}")
        return user
    return checker
