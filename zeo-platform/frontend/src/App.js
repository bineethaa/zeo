import React from "react";
import ZeoCareNetwork from "./pages/zeo/ZeoCareNetwork";
import ZeoConnectedHome from "./pages/zeo/ZeoConnectedHome";
import ZeoWorkspace from "./pages/zeo/ZeoWorkspace";
import ZeoPublicSite from "./pages/zeo/ZeoPublicSite";
import ZeoRoleHub from "./pages/zeo/ZeoRoleHub";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider, useAuth, roleHome } from "./lib/auth";
import Landing from "./pages/Landing";
import Login from "./pages/Login";
import { ForgotPassword, ResetPassword } from "./pages/PasswordResetPages";
import Register from "./pages/Register";
import PatientRegister from "./pages/PatientRegister";
import { SuperAdminSettings, ClinicSettings, ClinicTaxSettings } from "./pages/SettingsPages";
import ActivateClinic from "./pages/ActivateClinic";
import ClinicApplicationsPage from "./pages/superadmin/ClinicApplicationsPage";
import PublicBooking from "./pages/PublicBooking";
import { PublicWebsite } from "./pages/PublicWebsite";
import { PublicClinicsDirectory, PublicDoctorsDirectory, PublicDoctorDetail } from "./pages/PublicDirectoryPages";
import ApiDocumentationPage from "./pages/ApiDocumentationPage";
import { SuperAdminOverview, SuperAdminPlans, SuperAdminAudit, links as superLinks } from "./pages/superadmin/SuperAdminPages";
import { WebhookEventsPage } from "./pages/superadmin/WebhookEventsPage";
import SuperAdminClinicsListPage from "./pages/superadmin/SuperAdminClinicsListPage";
import SuperAdminClinicViewPage from "./pages/superadmin/SuperAdminClinicViewPage";
import SuperAdminClinicEditPage from "./pages/superadmin/SuperAdminClinicEditPage";
import SuperAdminClinicCreatePage from "./pages/superadmin/SuperAdminClinicCreatePage";
import SuperAdminReportsPage from "./pages/superadmin/SuperAdminReportsPage";
import { ClinicDoctorsListPage, ClinicDoctorDetailPage, ClinicDoctorEditPage } from "./pages/clinicadmin/DoctorModulePages";
import { ClinicServicesListPage, ClinicServiceDetailPage, ClinicServiceEditPage } from "./pages/clinicadmin/ServicesModulePages";
import { ClinicFollowupsListPage, ClinicFollowupDetailPage } from "./pages/clinicadmin/FollowupsModulePages";
import { ClinicAppointmentsListPage, ClinicAppointmentDetailPage } from "./pages/clinicadmin/AppointmentsModulePages";
import SuperAdminPatientsListPage from "./pages/superadmin/SuperAdminPatientsListPage";
import { SuperAdminEncountersPage } from "./pages/superadmin/SuperAdminEncountersPage";
import PlatformBillingPage from "./pages/superadmin/PlatformBillingPage";
import SuperAdminDashboardV2 from "./pages/superadmin/SuperAdminDashboardV2";
import { PricingPlansListPage, PricingPlanEditorPage } from "./pages/superadmin/PricingPlansPages";
import { ClinicSubscriptionPage } from "./pages/superadmin/ClinicSubscriptionPage";
import SuperAdminIntegrations from "./pages/superadmin/SuperAdminIntegrationsPage";
import ClinicAdminIntegrations from "./pages/clinicadmin/ClinicAdminIntegrationsPage";
import ClinicUnavailable from "./pages/ClinicUnavailable";
import { ClinicWebsiteCMS } from "./pages/clinicadmin/ClinicWebsiteCMS";
import { ClinicBillingPage } from "./pages/clinicadmin/ClinicBillingPage";
import { ClinicOverview, ClinicVisitQueue, ClinicProfilePage, ClinicDoctors, ClinicServices, ClinicStaff, ClinicAppointments, ClinicBilling, ClinicReports, links as clinicLinks } from "./pages/clinicadmin/ClinicAdminPages";
import ClinicBranchesPage from "./pages/clinicadmin/ClinicBranchesPage";
import { Patient360Page } from "./pages/patient360/Patient360Page";
import { ClinicPatientsListPage, ClinicPatientFormPage } from "./pages/clinicadmin/PatientsModulePages";
import { UsersPage, UserFormPage, RolesPage, RoleFormPage } from "./pages/rbac/RBACPages";
import { DoctorOverview, DoctorAppointments, DoctorEncounters, DoctorChains, DoctorPatients, DoctorBilling, DoctorAvailability, links as doctorLinks } from "./pages/doctor/DoctorPages";
import { TreatmentChainList, TreatmentChainDetail } from "./pages/doctor/TreatmentChainPages";
import { EncounterSummaryPage } from "./pages/clinical/EncounterSummaryPage";
import { ClinicEncountersPage } from "./pages/clinical/ClinicEncountersPage";
import { ReceptionOverview, ReceptionQueue, ReceptionBook, ReceptionPatients, ReceptionBilling, links as receptionLinks } from "./pages/reception/ReceptionPages";
import { PatientOverview, PatientAppointments, PatientPrescriptions, PatientInvoices, PatientEncounters, PatientBookAppointment, links as patientLinks } from "./pages/patient/PatientPages";
import MyProfilePage from "./pages/MyProfilePage";
import { Mascot } from "./components/Mascot";
import { PermissionProvider, useCan, useCanAny, usePermissions } from "./lib/permissions";

import { isPortalWorkspaceDenied } from "./lib/workspaceAccess";

function Protected({ roles, perm, anyPerm, children }) {
  const { user, loading } = useAuth();
  const { loading: permissionsLoading } = usePermissions();
  const permProbe = useCan(perm || "__no_perm_required__");
  const anyPermProbe = useCanAny(anyPerm || "__no_any_perm_required__");
  const hasPerm = perm ? permProbe : true;
  const hasAnyPerm = anyPerm ? anyPermProbe : true;
  if (loading || ((perm || anyPerm) && permissionsLoading)) return <div className="min-h-screen flex items-center justify-center"><Mascot size={80} className="mg-float" /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password && window.location.pathname !== "/my-profile") return <Navigate to="/my-profile" replace />;
  const access = user.clinic_access;
  if (user.role !== "super_admin" && user.clinic_id && access && !access.accessible) {
    return <Navigate to="/clinic-unavailable" replace />;
  }
  // Portal roles cannot use shared permissions to enter staff workspaces,
  // whether or not the route also declares a staff-role list.
  if (isPortalWorkspaceDenied(user.role, roles, Boolean(perm || anyPerm))) {
    return <Navigate to={roleHome(user.role)} replace />;
  }
  // Permission-first: if a `perm`/`anyPerm` is supplied AND user has it, allow regardless of role.
  // Otherwise fall back to role gating. Super admin always passes.
  const hasExplicitGate = Boolean(perm || anyPerm);
  const passesPerm = hasExplicitGate ? (hasPerm && hasAnyPerm) : true;
  const passesRole = !roles || roles.includes(user.role);
  if (user.role === "super_admin" || (hasExplicitGate ? passesPerm : passesRole)) {
    // If perm gate was explicitly set and user doesn't have it (and no role match) → deny.
    if (hasExplicitGate && !passesPerm) {
      return <UnauthorizedPage />;
    }
    return children;
  }
  return hasExplicitGate ? <UnauthorizedPage /> : <Navigate to={roleHome(user.role)} replace />;
}

const CLINIC_WORKSPACE_ROLES = [
  "clinic_admin",
  "super_admin",
  "nurse",
  "billing_staff",
  "lab_staff",
  "support_staff",
];

function UnauthorizedPage() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50">
      <div className="text-center max-w-md p-8">
        <div className="text-6xl mb-3">🔒</div>
        <h1 className="text-2xl font-extrabold text-mg-navy">Access denied</h1>
        <p className="text-sm text-slate-600 mt-2">You do not have permission to access this page. Please contact your admin if you believe this is in error.</p>
        <button onClick={() => window.history.back()} className="mt-5 mg-btn-secondary inline-block">Go back</button>
      </div>
    </div>
  );
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <PermissionProvider>
          <Toaster position="top-right" richColors />
          <Routes>
        <Route path="/zeo-roles" element={<ZeoRoleHub />} />
          <Route path="/" element={<ZeoPublicSite />} />
          <Route path="/zeo-preview" element={<ZeoWorkspace />} />
          <Route path="/medigenie-reference" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/care" element={<Protected><ZeoCareNetwork /></Protected>} />
          <Route path="/software" element={<Navigate to="/login" replace />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/register" element={<Register />} />
          <Route path="/register/patient" element={<PatientRegister />} />
          <Route path="/activate-clinic" element={<ActivateClinic />} />
          <Route path="/clinic/:slug" element={<PublicWebsite />} />
          <Route path="/clinics" element={<PublicClinicsDirectory />} />
          <Route path="/doctors" element={<PublicDoctorsDirectory />} />
          <Route path="/doctors/:id" element={<PublicDoctorDetail />} />
          <Route path="/clinic-unavailable" element={<ClinicUnavailable />} />
          <Route path="/my-profile" element={<Protected><MyProfilePage /></Protected>} />

          {/* Super Admin */}
          <Route path="/super-admin" element={<Protected roles={["super_admin"]}><ZeoConnectedHome links={superLinks} /></Protected>} />
          <Route path="/super-admin/clinics" element={<Protected roles={["super_admin"]}><SuperAdminClinicsListPage /></Protected>} />
          <Route path="/super-admin/applications" element={<Protected roles={["super_admin"]}><ClinicApplicationsPage /></Protected>} />
          <Route path="/super-admin/clinics/new" element={<Protected roles={["super_admin"]}><SuperAdminClinicCreatePage /></Protected>} />
          <Route path="/super-admin/clinics/:id" element={<Protected roles={["super_admin"]}><SuperAdminClinicViewPage /></Protected>} />
          <Route path="/super-admin/clinics/:id/edit" element={<Protected roles={["super_admin"]}><SuperAdminClinicEditPage /></Protected>} />
          <Route path="/super-admin/clinics/:id/subscription" element={<Protected roles={["super_admin"]}><ClinicSubscriptionPage /></Protected>} />
          <Route path="/super-admin/plans" element={<Protected roles={["super_admin"]}><PricingPlansListPage /></Protected>} />
          <Route path="/super-admin/plans/new" element={<Protected roles={["super_admin"]}><PricingPlanEditorPage mode="create" /></Protected>} />
          <Route path="/super-admin/plans/:id" element={<Protected roles={["super_admin"]}><PricingPlanEditorPage mode="edit" /></Protected>} />
          <Route path="/super-admin/legacy-plans" element={<Protected roles={["super_admin"]}><SuperAdminPlans /></Protected>} />
          <Route path="/super-admin/audit" element={<Protected roles={["super_admin"]}><SuperAdminAudit /></Protected>} />
          <Route path="/super-admin/webhooks" element={<Protected roles={["super_admin"]}><WebhookEventsPage /></Protected>} />
          <Route path="/super-admin/reports" element={<Protected roles={["super_admin"]}><SuperAdminReportsPage /></Protected>} />
          <Route path="/super-admin/integrations" element={<Protected roles={["super_admin"]}><SuperAdminIntegrations /></Protected>} />
          <Route path="/super-admin/api-docs" element={<Protected roles={["super_admin"]}><ApiDocumentationPage /></Protected>} />
          <Route path="/super-admin/settings" element={<Protected roles={["super_admin"]}><SuperAdminSettings /></Protected>} />
          <Route path="/super-admin/settings/integrations" element={<Protected roles={["super_admin"]}><SuperAdminIntegrations /></Protected>} />
          <Route path="/super-admin/settings/api-docs" element={<Protected roles={["super_admin"]}><ApiDocumentationPage /></Protected>} />
          <Route path="/super-admin/settings/plans" element={<Protected roles={["super_admin"]}><PricingPlansListPage /></Protected>} />
          <Route path="/super-admin/settings/roles" element={<Protected roles={["super_admin"]}><RolesPage links={superLinks} homeBase="/super-admin" /></Protected>} />
          <Route path="/super-admin/users" element={<Protected roles={["super_admin"]}><UsersPage links={superLinks} homeBase="/super-admin" /></Protected>} />
          <Route path="/super-admin/users/new" element={<Protected roles={["super_admin"]}><UserFormPage links={superLinks} homeBase="/super-admin" mode="create" /></Protected>} />
          <Route path="/super-admin/users/:id" element={<Protected roles={["super_admin"]}><UserFormPage links={superLinks} homeBase="/super-admin" mode="edit" /></Protected>} />
          <Route path="/super-admin/roles" element={<Protected roles={["super_admin"]}><RolesPage links={superLinks} homeBase="/super-admin" /></Protected>} />
          <Route path="/super-admin/roles/new" element={<Protected roles={["super_admin"]}><RoleFormPage links={superLinks} homeBase="/super-admin" mode="create" /></Protected>} />
          <Route path="/super-admin/roles/:id" element={<Protected roles={["super_admin"]}><RoleFormPage links={superLinks} homeBase="/super-admin" mode="edit" /></Protected>} />
          <Route path="/super-admin/patients" element={<Protected roles={["super_admin"]}><SuperAdminPatientsListPage links={superLinks} /></Protected>} />
          <Route path="/super-admin/encounters" element={<Protected roles={["super_admin"]}><SuperAdminEncountersPage /></Protected>} />
          <Route path="/super-admin/invoices" element={<Protected roles={["super_admin"]}><Navigate to="/super-admin/platform-billing" replace /></Protected>} />
          <Route path="/super-admin/platform-billing" element={<Protected roles={["super_admin"]}><PlatformBillingPage /></Protected>} />
          <Route path="/super-admin/patients/:id" element={<Protected roles={["super_admin"]}><Patient360Page links={superLinks} homeBase="/super-admin" apiBase="/admin/patients" /></Protected>} />
          <Route path="/super-admin/encounters/:id" element={<Protected roles={["super_admin"]}><EncounterSummaryPage mode="admin" homeBase="/super-admin" links={superLinks} /></Protected>} />

          {/* Clinic Admin (also super_admin when impersonating) */}
          <Route path="/clinic-admin" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="dashboard.view"><ZeoConnectedHome links={clinicLinks} /></Protected>} />
          <Route path="/clinic-admin/profile" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="dashboard.view"><ClinicProfilePage /></Protected>} />
          <Route path="/clinic-admin/branches" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="settings.view"><ClinicBranchesPage /></Protected>} />
          <Route path="/clinic-admin/doctors" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="doctors.view"><ClinicDoctorsListPage /></Protected>} />
          <Route path="/clinic-admin/doctors/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="doctors.create"><ClinicDoctorEditPage /></Protected>} />
          <Route path="/clinic-admin/doctors/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="doctors.view"><ClinicDoctorDetailPage /></Protected>} />
          <Route path="/clinic-admin/doctors/:id/edit" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="doctors.edit"><ClinicDoctorEditPage /></Protected>} />
          <Route path="/clinic-admin/services" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.view"><ClinicServicesListPage /></Protected>} />
          <Route path="/clinic-admin/services/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.create"><ClinicServiceEditPage /></Protected>} />
          <Route path="/clinic-admin/services-x" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.view"><ClinicServicesListPage /></Protected>} />
          <Route path="/clinic-admin/services-x/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.create"><ClinicServiceEditPage /></Protected>} />
          <Route path="/clinic-admin/services-x/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.view"><ClinicServiceDetailPage /></Protected>} />
          <Route path="/clinic-admin/services-x/:id/edit" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.edit"><ClinicServiceEditPage /></Protected>} />
          <Route path="/clinic-admin/services-legacy" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="services.view"><ClinicServices /></Protected>} />
          <Route path="/clinic-admin/followups" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="followups.view"><ClinicFollowupsListPage /></Protected>} />
          <Route path="/clinic-admin/followups/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="followups.view"><ClinicFollowupDetailPage /></Protected>} />
          <Route path="/clinic-admin/appointments" element={<Protected perm="appointments.view"><ClinicAppointmentsListPage /></Protected>} />
          <Route path="/clinic-admin/queue" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="appointments.view"><ClinicVisitQueue /></Protected>} />
          <Route path="/clinic-admin/appointments-x" element={<Protected perm="appointments.view"><ClinicAppointmentsListPage /></Protected>} />
          <Route path="/clinic-admin/appointments-x/:id" element={<Protected perm="appointments.view"><ClinicAppointmentDetailPage /></Protected>} />
          <Route path="/clinic-admin/appointments-legacy" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="appointments.view"><ClinicAppointments /></Protected>} />
          <Route path="/clinic-admin/staff" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="staff.view"><ClinicStaff /></Protected>} />
          <Route path="/clinic-admin/staff/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="staff.create"><ClinicStaff createOnLoad /></Protected>} />
          <Route path="/clinic-admin/patients" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="patients.view"><ClinicPatientsListPage links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/patients/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="patients.create"><ClinicPatientFormPage links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/patients/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="patients.view_details"><Patient360Page links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/billing" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="billing.view"><ClinicBilling /></Protected>} />
          <Route path="/clinic-admin/reports" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="reports.revenue"><ClinicReports /></Protected>} />
          <Route path="/clinic-admin/website" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="clinic_website.view"><ClinicWebsiteCMS /></Protected>} />
          <Route path="/clinic-admin/users" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="users.view"><UsersPage links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/users/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="users.create"><UserFormPage links={clinicLinks} homeBase="/clinic-admin" mode="create" /></Protected>} />
          <Route path="/clinic-admin/users/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="users.edit"><UserFormPage links={clinicLinks} homeBase="/clinic-admin" mode="edit" /></Protected>} />
          <Route path="/clinic-admin/roles" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="roles.view"><RolesPage links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/roles/new" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="roles.create"><RoleFormPage links={clinicLinks} homeBase="/clinic-admin" mode="create" /></Protected>} />
          <Route path="/clinic-admin/roles/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="roles.view"><RoleFormPage links={clinicLinks} homeBase="/clinic-admin" mode="edit" /></Protected>} />
          <Route path="/clinic-admin/integrations" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="clinic_integrations.view"><ClinicAdminIntegrations /></Protected>} />
          <Route path="/clinic-admin/subscription" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="subscriptions.view"><ClinicBillingPage /></Protected>} />
          <Route path="/clinic-admin/settings" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="settings.view"><ClinicSettings /></Protected>} />
          <Route path="/clinic-admin/settings/profile" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="dashboard.view"><ClinicProfilePage /></Protected>} />
          <Route path="/clinic-admin/settings/branches" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="settings.view"><ClinicBranchesPage /></Protected>} />
          <Route path="/clinic-admin/settings/website" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="clinic_website.view"><ClinicWebsiteCMS /></Protected>} />
          <Route path="/clinic-admin/settings/tax" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="billing.view"><ClinicTaxSettings /></Protected>} />
          <Route path="/clinic-admin/settings/roles" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="roles.view"><RolesPage links={clinicLinks} homeBase="/clinic-admin" /></Protected>} />
          <Route path="/clinic-admin/settings/integrations" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="clinic_integrations.view"><ClinicAdminIntegrations /></Protected>} />
          <Route path="/clinic-admin/settings/subscription" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="subscriptions.view"><ClinicBillingPage /></Protected>} />
          <Route path="/clinic-admin/encounters" element={<Protected perm="encounters.view"><ClinicEncountersPage /></Protected>} />
          <Route path="/clinic-admin/encounters/:id" element={<Protected roles={CLINIC_WORKSPACE_ROLES} perm="encounters.view"><EncounterSummaryPage mode="clinic-admin" homeBase="/clinic-admin" links={clinicLinks} /></Protected>} />

          {/* Doctor */}
          <Route path="/doctor" element={<Protected roles={["doctor"]}><ZeoConnectedHome links={doctorLinks} /></Protected>} />
          <Route path="/doctor/appointments" element={<Protected roles={["doctor"]}><DoctorAppointments /></Protected>} />
          <Route path="/doctor/availability" element={<Protected roles={["doctor"]}><DoctorAvailability /></Protected>} />
          <Route path="/doctor/encounters" element={<Protected roles={["doctor"]}><DoctorEncounters /></Protected>} />
          <Route path="/doctor/encounter/:id" element={<Protected roles={["doctor"]}><EncounterSummaryPage links={doctorLinks} homeBase="/doctor" /></Protected>} />
          <Route path="/doctor/chains" element={<Protected roles={["doctor"]} perm="chains.view"><TreatmentChainList /></Protected>} />
          <Route path="/doctor/chains/:chainId" element={<Protected roles={["doctor"]} perm="chains.view"><TreatmentChainDetail /></Protected>} />
          <Route path="/doctor/followups" element={<Protected roles={["doctor"]} perm="followups.view"><ClinicFollowupsListPage workspaceLinks={doctorLinks} homeBase="/doctor" /></Protected>} />
          <Route path="/doctor/followups/:id" element={<Protected roles={["doctor"]} perm="followups.view"><ClinicFollowupDetailPage workspaceLinks={doctorLinks} homeBase="/doctor" /></Protected>} />
          <Route path="/doctor/billing" element={<Protected roles={["doctor"]} perm="billing.view"><DoctorBilling /></Protected>} />

          <Route path="/doctor/patients" element={<Protected roles={["doctor"]}><ClinicPatientsListPage links={doctorLinks} homeBase="/doctor" /></Protected>} />
          <Route path="/doctor/patients/new" element={<Protected roles={["doctor"]} perm="patients.create"><ClinicPatientFormPage links={doctorLinks} homeBase="/doctor" /></Protected>} />
          <Route path="/doctor/patients/:id" element={<Protected roles={["doctor"]} perm="patients.view_details"><Patient360Page links={doctorLinks} homeBase="/doctor" /></Protected>} />

          {/* Reception */}
          <Route path="/reception" element={<Protected roles={["receptionist"]}><ZeoConnectedHome links={receptionLinks} /></Protected>} />
          <Route path="/reception/queue" element={<Protected roles={["receptionist"]}><ReceptionQueue /></Protected>} />
          <Route path="/reception/book" element={<Protected roles={["receptionist"]}><ReceptionBook /></Protected>} />
          <Route path="/reception/patients" element={<Protected roles={["receptionist"]}><ClinicPatientsListPage links={receptionLinks} homeBase="/reception" /></Protected>} />
          <Route path="/reception/patients/new" element={<Protected roles={["receptionist"]} perm="patients.create"><ClinicPatientFormPage links={receptionLinks} homeBase="/reception" /></Protected>} />
          <Route path="/reception/patients/:id" element={<Protected roles={["receptionist"]} perm="patients.view_details"><Patient360Page links={receptionLinks} homeBase="/reception" /></Protected>} />
          <Route path="/reception/billing" element={<Protected roles={["receptionist"]}><ReceptionBilling /></Protected>} />
          <Route path="/reception/encounters/:id" element={<Protected roles={["receptionist"]} perm="encounters.view"><EncounterSummaryPage mode="admin" homeBase="/reception" links={receptionLinks} /></Protected>} />

          {/* Patient */}
          <Route path="/patient" element={<Protected roles={["patient"]}><ZeoConnectedHome links={patientLinks} /></Protected>} />
          <Route path="/patient/book" element={<Protected roles={["patient"]}><PatientBookAppointment /></Protected>} />
          <Route path="/patient/profile" element={<Protected roles={["patient"]}><Patient360Page links={patientLinks} homeBase="/patient" /></Protected>} />
          <Route path="/patient/encounters" element={<Navigate to="/patient/profile" replace />} />
          <Route path="/patient/encounters/:id" element={<Navigate to="/patient/profile" replace />} />
          <Route path="/patient/appointments" element={<Protected roles={["patient"]}><PatientAppointments /></Protected>} />
          <Route path="/patient/prescriptions" element={<Protected roles={["patient"]}><PatientPrescriptions /></Protected>} />
          <Route path="/patient/invoices" element={<Protected roles={["patient"]}><PatientInvoices /></Protected>} />

          <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </PermissionProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
