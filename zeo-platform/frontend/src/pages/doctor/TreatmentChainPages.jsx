import React, { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import api from "../../lib/api";
import { DashboardLayout } from "../../components/DashboardLayout";
import { links } from "./DoctorPages";

export function chainDate(value, timezone) {
  if (!value || Number.isNaN(new Date(value).getTime())) return "Not recorded";
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: timezone || "Asia/Kolkata" }).format(new Date(value));
}

function useChainData(path, query) {
  const [state, setState] = useState({ data: null, loading: true, error: "" });
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState({ data: null, loading: true, error: "" });
    api.get(path, { params: Object.fromEntries(new URLSearchParams(query)) }).then(({ data }) => {
      if (!cancelled) setState({ data, loading: false, error: "" });
    }).catch(error => {
      if (!cancelled) setState({ data: null, loading: false, error: error.response?.status === 404 ? "Treatment chain not found or not available to this account." : error.response?.status === 422 ? "Check the date and time range; From must be before To." : "Unable to load treatment chains. Please try again." });
    });
    return () => { cancelled = true; };
  }, [path, query, retry]);
  return { ...state, retry: () => setRetry(value => value + 1) };
}

function StateMessage({ loading, error, retry }) {
  if (loading) return <p role="status" className="mg-card">Loading treatment records…</p>;
  if (error) return <div role="alert" className="mg-card"><p>{error}</p><button className="mg-btn-secondary mt-3" onClick={retry}>Try again</button></div>;
  return null;
}

function Pages({ data, change }) {
  if (!data) return null;
  return <nav aria-label="Results pages" className="flex flex-wrap items-center justify-between gap-3 mt-4">
    <span>{data.total} records · Page {data.page} of {Math.max(1, Math.ceil(data.total / data.limit))}</span>
    <div className="flex gap-3"><button className="mg-btn-secondary" disabled={data.page <= 1} onClick={() => change(data.page - 1)}>Previous</button><button className="mg-btn-secondary" disabled={data.page * data.limit >= data.total} onClick={() => change(data.page + 1)}>Next</button></div>
  </nav>;
}

export function TreatmentChainList() {
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState(() => Object.fromEntries(params));
  const query = params.toString();
  const state = useChainData("/doctor-treatment-chains", query);
  const { data } = state;
  useEffect(() => { setFilters(Object.fromEntries(new URLSearchParams(query))); }, [query]);
  const field = (key, label, type = "text") => <label className="text-sm">{label}<input className="mg-input mt-1 w-full" type={type} value={filters[key] || ""} onChange={e => setFilters(current => ({ ...current, [key]: e.target.value }))} /></label>;
  return <DashboardLayout links={links} title="Treatment Chains">
    <p className="text-slate-600 mb-4">Open a treatment chain to review the patient and your related encounters.</p>
    <form className="mg-card mb-4" onSubmit={e => { e.preventDefault(); setParams(Object.fromEntries(Object.entries({ ...filters, page: "1" }).filter(([, value]) => value))); }}>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <label className="text-sm">Doctor<select className="mg-input mt-1 w-full" value={filters.doctor_id || ""} onChange={e => setFilters(current => ({ ...current, doctor_id: e.target.value }))}><option value="">My authorized records</option>{data?.doctor && <option value={data.doctor.doctor_id}>{data.doctor.name}</option>}</select></label>
        {field("q", "Patient name, mobile, email or ID")}
        {field("date_from", "Chain started from", "date")}{field("date_to", "Chain started to", "date")}
        {field("time_from", "Start time from", "time")}{field("time_to", "Start time to", "time")}
      </div>
      <p className="text-xs text-slate-500 mt-3">Dates and times refer to the chain start in {data?.timezone || "the clinic timezone"}. Doctor access remains restricted to your own records.</p>
      <div className="flex gap-3 mt-3"><button className="mg-btn-primary" type="submit">Apply filters</button><button className="mg-btn-secondary" type="button" onClick={() => { setFilters({}); setParams({}); }}>Clear filters</button></div>
    </form>
    <StateMessage {...state} />
    {data && <><div className="grid grid-cols-1 md:grid-cols-2 gap-4">{data.items.map(chain => <article className="mg-card" key={chain.chain_id}>
      <div className="flex justify-between gap-3"><h2 className="font-bold text-lg"><Link className="text-mg-medical underline" to={`/doctor/chains/${chain.chain_id}?${query}`}>{chain.title || "Untitled treatment chain"}</Link></h2><span>{chain.status}</span></div>
      <p className="font-semibold mt-2">{chain.patient?.name || "Patient unavailable"}</p><p>{chain.patient?.phone || ""}</p>
      <p className="text-slate-600 my-2">{chain.main_problem || "No problem summary recorded"}</p>
      <p className="text-sm">{chain.doctor_name} · {chain.encounter_count} encounters</p><p className="text-sm">Started {chainDate(chain.start_date, data.timezone)}</p>
      <Link className="inline-block text-mg-medical underline mt-3" to={`/doctor/chains/${chain.chain_id}?${query}`}>View chain and encounters</Link>
    </article>)}</div>{!data.items.length && <p className="mg-card" role="status">No treatment chains match these filters.</p>}<Pages data={data} change={page => setParams({ ...Object.fromEntries(params), page: String(page) })} /></>}
  </DashboardLayout>;
}

export function TreatmentChainDetail() {
  const { chainId } = useParams();
  const [params] = useSearchParams();
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [chainId]);
  const state = useChainData(`/doctor-treatment-chains/${encodeURIComponent(chainId)}`, `page=${page}`);
  const { data } = state;
  return <DashboardLayout links={links} title="Treatment Chain">
    <Link className="text-mg-medical underline inline-block mb-4" to={`/doctor/chains?${params.toString()}`}>Back to treatment chains</Link>
    <StateMessage {...state} />
    {data && <>
      <section className="mg-card mb-4"><h2 className="text-xl font-bold">{data.chain.title || "Treatment chain"}</h2><p>{data.chain.status} · Started {chainDate(data.chain.start_date, data.timezone)}</p><p className="mt-3 whitespace-pre-wrap">{data.chain.main_problem || "No problem summary recorded"}</p><p className="mt-2">Doctor: {data.doctor.name}</p>
        {data.chain.closed_date && <p>Closed {chainDate(data.chain.closed_date, data.timezone)}</p>}{data.chain.outcome_notes && <p className="mt-2 whitespace-pre-wrap">Outcome: {data.chain.outcome_notes}</p>}
      </section>
      <section className="mg-card mb-4"><h2 className="font-bold text-lg">Patient details</h2>{data.patient ? <><Link className="text-mg-medical underline font-semibold" to={`/doctor/patients/${data.patient.patient_id}`}>{data.patient.name}</Link><dl className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-3">{[["Patient ID", data.patient.patient_id], ["Mobile", data.patient.phone], ["Email", data.patient.email], ["Gender", data.patient.gender], ["Date of birth", data.patient.dob]].map(([label, value]) => <div key={label}><dt className="text-sm text-slate-500">{label}</dt><dd className="break-words">{value || "Not recorded"}</dd></div>)}</dl><p className="text-sm mt-3">Open Patient 360 for the permitted medical history, prescriptions, follow-ups and billing records.</p></> : <p>Patient details unavailable.</p>}</section>
      <section><h2 className="text-lg font-bold mb-3">Encounter timeline ({data.total})</h2><p className="text-sm text-slate-500 mb-3">Your authorized encounters · newest first · {data.timezone}</p>{data.encounters.map(enc => <article className="mg-card mb-3" key={enc.encounter_id}><div className="flex justify-between gap-3"><Link className="font-semibold text-mg-medical underline" to={`/doctor/encounter/${enc.encounter_id}`}>{chainDate(enc.encounter_datetime || enc.created_at, data.timezone)}</Link><span>{enc.status}</span></div><p className="mt-2">Complaint: {enc.chief_complaint || "Not recorded"}</p><p>Diagnosis: {enc.diagnosis || "Not recorded"}</p><Link className="inline-block mt-2 text-mg-medical underline" to={`/doctor/encounter/${enc.encounter_id}`}>Open encounter</Link></article>)}{!data.total && <p className="mg-card">No encounters recorded in your scope for this chain.</p>}<Pages data={data} change={setPage} /></section>
    </>}
  </DashboardLayout>;
}
