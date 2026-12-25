import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Building2, Cable, Code2, CreditCard, FileText, Globe2, Landmark, Map, Package, Receipt, Settings, ShieldCheck, Users } from "lucide-react";
import { DashboardLayout } from "../components/DashboardLayout";
import api, { apiErrorMessage } from "../lib/api";
import { toast } from "sonner";
import { links as superLinks } from "./superadmin/SuperAdminPages";
import { useClinicLinks } from "./clinicadmin/ClinicAdminPages";

function SettingsGrid({ groups }) {
  return <div className="space-y-7">{groups.map((group) => <section key={group.title}>
    <div className="mb-3"><h2 className="text-lg font-extrabold text-mg-navy">{group.title}</h2><p className="text-sm text-slate-500">{group.description}</p></div>
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{group.items.map(({ to, title, text, icon: Icon }) =>
      <Link to={to} key={to} className="mg-card group flex items-start gap-4 transition hover:-translate-y-0.5 hover:border-blue-200 hover:shadow-md">
        <span className="rounded-xl bg-blue-50 p-3 text-mg-medical"><Icon className="h-5 w-5" /></span>
        <span><strong className="block text-mg-navy group-hover:text-mg-medical">{title}</strong><span className="mt-1 block text-sm leading-5 text-slate-500">{text}</span></span>
      </Link>)}</div>
  </section>)}</div>;
}

export function SuperAdminSettings() {
  const groups = [
    { title: "Platform configuration", description: "Connections and technical resources used across MediGenie.", items: [
      { to: "/super-admin/settings/integrations", title: "Integrations", text: "SMTP, reCAPTCHA, payment gateways, messaging, calendar and AI providers.", icon: Cable },
      { to: "/super-admin/settings/api-docs", title: "API documentation", text: "Review and download protected integration documentation.", icon: Code2 },
    ]},
    { title: "Commercial settings", description: "Control packages and subscription rules.", items: [
      { to: "/super-admin/settings/plans", title: "Pricing plans", text: "Packages, features, limits, trial periods and branch allowances.", icon: Package },
      { to: "/super-admin/platform-billing", title: "Renewals & payments", text: "Online and offline clinic subscription collections.", icon: CreditCard },
    ]},
    { title: "Access and governance", description: "Platform-level access controls and auditability.", items: [
      { to: "/super-admin/settings/roles", title: "Roles & permissions", text: "Define platform access and permission sets.", icon: ShieldCheck },
      { to: "/super-admin/users", title: "Platform users", text: "Manage authorised Super Admin and platform accounts.", icon: Users },
      { to: "/super-admin/audit", title: "Audit logs", text: "Review sensitive configuration and administrative activity.", icon: FileText },
    ]},
  ];
  return <DashboardLayout links={superLinks} title="Settings"><SettingsGrid groups={groups} /></DashboardLayout>;
}

export function ClinicSettings() {
  const links = useClinicLinks();
  const groups = [
    { title: "Clinic identity", description: "Business information shown to staff and patients.", items: [
      { to: "/clinic-admin/settings/profile", title: "Clinic profile", text: "Clinic name, contact details, logo, address, departments and public listing.", icon: Building2 },
      { to: "/clinic-admin/settings/branches", title: "Organization & branches", text: "Locations, branch structure and operating context.", icon: Map },
      { to: "/clinic-admin/settings/website", title: "Website & public page", text: "Website content, services, gallery, FAQs and publishing.", icon: Globe2 },
    ]},
    { title: "Finance and tax", description: "Invoice identity, currency and statutory tax configuration.", items: [
      { to: "/clinic-admin/settings/tax", title: "GST, VAT & invoicing", text: "GSTIN, VAT/tax registration, tax mode, state, country, currency and invoice prefix.", icon: Receipt },
      { to: "/clinic-admin/settings/subscription", title: "Plan & subscription", text: "Current MediGenie package, usage and subscription payments.", icon: CreditCard },
    ]},
    { title: "Security and connections", description: "Clinic access policy and external providers.", items: [
      { to: "/clinic-admin/settings/roles", title: "Roles & permissions", text: "Control what clinic staff can view and change.", icon: ShieldCheck },
      { to: "/clinic-admin/settings/integrations", title: "Clinic integrations", text: "Patient payments, email, messaging and calendar connections.", icon: Cable },
    ]},
  ];
  return <DashboardLayout links={links} title="Settings"><SettingsGrid groups={groups} /></DashboardLayout>;
}

export function ClinicTaxSettings() {
  const links = useClinicLinks();
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/billing/template").then((r) => setForm(r.data)).catch((e) => toast.error(apiErrorMessage(e, "Tax settings could not be loaded"))); }, []);
  const set = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  const save = async (event) => { event.preventDefault(); setBusy(true); try { await api.put("/billing/template", form); toast.success("Tax and invoice settings saved"); } catch (e) { toast.error(apiErrorMessage(e, "Settings could not be saved")); } finally { setBusy(false); } };
  return <DashboardLayout links={links} title="GST, VAT & Invoicing Settings">{!form ? <div className="mg-card">Loading settings…</div> : <form onSubmit={save} className="mg-card max-w-4xl space-y-5">
    <div className="rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm text-mg-navy"><Landmark className="mr-2 inline h-4 w-4" />Configure the legal and tax identity printed on clinic invoices.</div>
    <div className="grid gap-4 md:grid-cols-2">{[["legal_name","Legal business name"],["registration_number","Business registration number"],["gstin","GSTIN"],["drug_license_number","Drug licence number(s)"],["phone","Clinic phone"],["email","Clinic email"],["tax_registration_number","Other tax registration number"],["state_code","State code"],["country_code","Country code"],["currency","Invoice currency"],["invoice_prefix","Invoice prefix"],["logo_url","Invoice logo URL"]].map(([key,label]) => <label key={key} className="text-sm font-semibold text-slate-700">{label}<input className="mg-input mt-1 block w-full" value={form[key] || ""} onChange={(e) => set(key, e.target.value)} /></label>)}</div>
    <label className="block text-sm font-semibold text-slate-700">Invoice address<textarea className="mg-input mt-1 block w-full" rows="3" value={form.address || ""} onChange={(e) => set("address", e.target.value)} /></label>
    <label className="block text-sm font-semibold text-slate-700">Default tax mode<select className="mg-input mt-1 block w-full" value={form.default_tax_mode || "none"} onChange={(e) => set("default_tax_mode", e.target.value)}><option value="none">No default tax</option><option value="cgst_sgst">GST — CGST + SGST</option><option value="igst">GST — IGST</option><option value="generic">VAT / other tax</option></select></label>
    {form.default_tax_mode !== "none" && <div className="rounded-xl border border-slate-200 p-4"><label className="block text-sm font-semibold text-slate-700">Default total tax rate (%)<input type="number" min="0" max="100" step="0.01" className="mg-input mt-1 block w-full" value={form.default_tax_rate ?? 0} onChange={(e) => set("default_tax_rate", Number(e.target.value))} /></label>{form.default_tax_mode === "cgst_sgst" && <p className="mt-2 text-sm text-slate-500">For a total GST rate of <strong>{Number(form.default_tax_rate || 0)}%</strong>, invoices split it equally as <strong>CGST {(Number(form.default_tax_rate || 0) / 2).toFixed(2)}%</strong> + <strong>SGST {(Number(form.default_tax_rate || 0) / 2).toFixed(2)}%</strong>.</p>}{form.default_tax_mode === "igst" && <p className="mt-2 text-sm text-slate-500">Invoices apply the full <strong>{Number(form.default_tax_rate || 0)}% IGST</strong>.</p>}{form.default_tax_mode === "generic" && <p className="mt-2 text-sm text-slate-500">Invoices apply <strong>{Number(form.default_tax_rate || 0)}%</strong> as VAT or other tax.</p>}</div>}
    <div className="flex justify-end"><button className="mg-btn-primary" disabled={busy}>{busy ? "Saving…" : "Save finance settings"}</button></div>
  </form>}</DashboardLayout>;
}
