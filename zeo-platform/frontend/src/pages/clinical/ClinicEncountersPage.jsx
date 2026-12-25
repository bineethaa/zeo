import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { DashboardLayout } from "../../components/DashboardLayout";
import { EmptyState } from "../../components/Common";
import { useClinicLinks } from "../clinicadmin/ClinicAdminPages";
import api from "../../lib/api";

export function ClinicEncountersPage() {
  const links = useClinicLinks();
  const [state, setState] = useState({ loading: true, rows: [], error: "" });
  const [filters, setFilters] = useState({ q: "", service: "", status: "", from: "", to: "" });
  useEffect(() => { setState((s) => ({...s, loading: true})); api.get("/encounters").then((r) => setState({ loading: false, rows: r.data || [], error: "" })).catch((e) => setState({ loading: false, rows: [], error: e?.response?.data?.detail || "Unable to load encounters." })); }, []);
  const rows = state.rows.filter((encounter) => {
    const patient = `${encounter.patient?.name || ""} ${encounter.patient?.phone || ""} ${encounter.patient_id || ""}`.toLowerCase();
    const day = String(encounter.encounter_datetime || encounter.created_at || "").slice(0, 10);
    return (!filters.q || patient.includes(filters.q.toLowerCase())) && (!filters.service || encounter.service_id === filters.service)
      && (!filters.status || String(encounter.status || "").toLowerCase() === filters.status.toLowerCase())
      && (!filters.from || day >= filters.from) && (!filters.to || day <= filters.to);
  });
  const services = Array.from(new Map(state.rows.filter(e => e.service_id).map(e => [e.service_id, e.service?.name || e.service_id])).entries());
  const change = (key, value) => setFilters(current => ({ ...current, [key]: value }));
  return <DashboardLayout links={links} title="Encounters">
    <div className="mg-card mb-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3"><label className="text-xs font-semibold text-slate-500">Patient<input className="mg-input block mt-1 w-full" placeholder="Name, mobile or patient ID" value={filters.q} onChange={e=>change("q",e.target.value)} /></label><label className="text-xs font-semibold text-slate-500">Service<select className="mg-input block mt-1 w-full" value={filters.service} onChange={e=>change("service",e.target.value)}><option value="">All services</option>{services.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label><label className="text-xs font-semibold text-slate-500">Status<select className="mg-input block mt-1 w-full" value={filters.status} onChange={e=>change("status",e.target.value)} data-testid="encounter-status-filter"><option value="">All encounters</option><option value="Draft">Draft</option><option value="In Progress">In progress</option><option value="waiting_for_doctor">Waiting</option><option value="in_consultation">In consultation</option><option value="Open">Open</option><option value="Completed">Completed</option><option value="Closed">Closed</option></select></label><label className="text-xs font-semibold text-slate-500">From<input type="date" className="mg-input block mt-1 w-full" value={filters.from} onChange={e=>change("from",e.target.value)} /></label><label className="text-xs font-semibold text-slate-500">To<input type="date" className="mg-input block mt-1 w-full" value={filters.to} onChange={e=>change("to",e.target.value)} /></label><div className="lg:col-span-5 text-right text-sm text-slate-500">{rows.length} encounter{rows.length === 1 ? "" : "s"}</div></div>
    {state.loading ? <div className="mg-card text-sm text-slate-500">Loading encounters…</div> : state.error ? <div className="mg-card text-sm text-red-600">{state.error}</div> : !rows.length ? <EmptyState title="No encounters match these filters" /> : <div className="mg-card overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left border-b"><th className="py-3">Patient</th><th>Doctor</th><th>Date</th><th>Status</th><th /></tr></thead><tbody>{rows.map((e) => <tr key={e.encounter_id} className="border-b last:border-0"><td className="py-3 font-semibold">{e.patient?.name || "Unknown patient"}</td><td>{e.doctor?.name || "Unassigned"}</td><td>{e.encounter_datetime ? new Date(e.encounter_datetime).toLocaleString() : "—"}</td><td>{String(e.status || "unknown").replaceAll("_", " ")}</td><td className="text-right"><Link className="text-mg-primary font-semibold" to={`/clinic-admin/encounters/${e.encounter_id}`}>View</Link></td></tr>)}</tbody></table></div>}
  </DashboardLayout>;
}
