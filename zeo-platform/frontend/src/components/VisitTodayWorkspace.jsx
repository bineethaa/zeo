import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, CalendarClock, CheckCircle2, Clock3, Play, RefreshCw, Stethoscope, UserPlus, Users, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import api from "../lib/api";
import { PatientSearchSelect } from "./PatientSearchSelect";

const STATE_LABELS = {
  scheduled: "Scheduled",
  checked_in: "Checked in",
  waiting: "Waiting",
  in_consultation: "In consultation",
  clinical_complete: "Clinical complete",
  visit_complete: "Visit complete",
};

const STATE_STYLES = {
  scheduled: "bg-blue-50 text-blue-700 border-blue-200",
  checked_in: "bg-amber-50 text-amber-700 border-amber-200",
  waiting: "bg-amber-50 text-amber-700 border-amber-200",
  in_consultation: "bg-purple-50 text-purple-700 border-purple-200",
  clinical_complete: "bg-emerald-50 text-emerald-700 border-emerald-200",
  visit_complete: "bg-slate-100 text-slate-600 border-slate-200",
};

const sourceLabel = (source) => source === "walk_in" ? "Walk-in" : source === "follow_up" ? "Follow-up" : "Appointment";

export function VisitTodayWorkspace({ mode = "reception", embedded = false }) {
  const navigate = useNavigate();
  const [data, setData] = useState({ items: [], counts: {} });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [starting, setStarting] = useState(null);
  const [completing, setCompleting] = useState(null);
  const isDoctor = mode === "doctor";

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try { setData((await api.get("/visits/today")).data); }
    catch (e) { setError(e?.response?.data?.detail || "Today's visit queue could not be loaded"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); const id = window.setInterval(load, 30000); return () => window.clearInterval(id); }, [load]);

  const checkIn = async (item) => {
    try {
      await api.post(`/visits/appointments/${item.appointment_id}/check-in`);
      toast.success(`${item.patient?.name || "Patient"} checked in`); load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Check-in failed"); }
  };

  const start = async (item) => {
    if (item.encounter_id) {
      navigate(`/doctor/encounter/${item.encounter_id}`); return;
    }
    try {
      const options = await api.get(`/encounters/chain-options/${item.patient_id}`, {
        params: item.appointment_id ? { appointment_id: item.appointment_id } : {},
      });
      setStarting({ item, options: options.data, decision: options.data.requires_decision ? "" : "no_chain", chainId: options.data.suggested_chain_id || "", title: "", complaint: item.visit_reason || "" });
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not prepare encounter"); }
  };

  const complete = async (item) => {
    setCompleting(item.visit_id);
    try {
      await api.post(`/visits/${item.visit_id}/complete`);
      toast.success(`${item.patient?.name || "Patient"} visit completed`);
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Visit could not be completed");
    } finally {
      setCompleting(null);
    }
  };

  const stats = useMemo(() => [
    ["Scheduled", data.counts?.scheduled || 0, CalendarClock, "text-blue-600"],
    ["Waiting", data.counts?.waiting || 0, Clock3, "text-amber-600"],
    ["In consultation", data.counts?.in_consultation || 0, Activity, "text-purple-600"],
    ["Clinical complete", data.counts?.clinical_complete || 0, CheckCircle2, "text-emerald-600"],
  ], [data.counts]);

  return <div className={embedded ? "" : "space-y-5"} data-testid={`${mode}-today-workspace`}>
    <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
      <div>
        <h2 className="text-xl font-extrabold text-mg-navy">{isDoctor ? "Today's appointments & queue" : "Front Desk Today"}</h2>
        <p className="text-sm text-slate-500">{data.date || "Today"} · {isDoctor ? "Your bookings, walk-ins and encounters for today" : "Arrivals, waiting queue and consultation progress"}</p>
      </div>
      <div className="flex gap-2">
        <button onClick={load} className="mg-btn-secondary" aria-label="Refresh visit queue"><RefreshCw className="w-4 h-4" /> Refresh</button>
        <button onClick={() => setWalkInOpen(true)} className="mg-btn-primary" data-testid={`${mode}-register-walkin`}><UserPlus className="w-4 h-4" /> Register walk-in</button>
      </div>
    </div>

    <div className="grid grid-cols-2 xl:grid-cols-4 gap-3 mb-5">
      {stats.map(([label, value, Icon, color]) => <div className="mg-card p-4" key={label}>
        <div className="flex justify-between"><span className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</span><Icon className={`w-4 h-4 ${color}`} /></div>
        <div className="text-2xl font-extrabold text-mg-navy mt-2">{value}</div>
      </div>)}
    </div>

    <section className="mg-card overflow-hidden" aria-labelledby={`${mode}-queue-title`}>
      <div className="p-4 border-b flex items-center justify-between">
        <div><h3 id={`${mode}-queue-title`} className="font-bold text-mg-navy flex items-center gap-2"><Users className="w-4 h-4 text-mg-medical" /> Live patient queue</h3><p className="text-xs text-slate-500 mt-1">Scheduled patients appear before check-in; checked-in patients receive a queue number.</p></div>
      </div>
      {loading && <div className="p-10 text-center text-slate-400">Loading today's visits…</div>}
      {error && <div className="p-5 text-red-700 bg-red-50">{error}</div>}
      {!loading && !error && !data.items?.length && <div className="p-12 text-center"><Stethoscope className="w-8 h-8 mx-auto text-slate-300" /><h4 className="font-bold text-mg-navy mt-3">No visits yet</h4><p className="text-sm text-slate-500">Appointments and walk-ins will appear here.</p></div>}
      {!loading && !error && data.items?.length > 0 && <div className="divide-y divide-slate-100">
        {data.items.map((item, index) => <article className="p-4 flex flex-col lg:flex-row lg:items-center gap-3" key={item.visit_id || item.appointment_id || index} data-testid={`visit-row-${item.visit_id || item.appointment_id}`}>
          <div className="w-16 shrink-0 text-center">
            {item.queue_number ? <><div className="text-[10px] uppercase text-slate-400">Queue</div><div className="text-xl font-extrabold text-mg-navy">{item.queue_number}</div></> : <div className="font-bold text-mg-navy text-sm">{item.scheduled_at ? new Date(item.scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—"}</div>}
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2"><strong className="text-mg-navy">{item.patient?.name || "Unknown patient"}</strong><span className="text-xs rounded-full border px-2 py-0.5 text-slate-600">{sourceLabel(item.source)}</span></div>
            <div className="text-xs text-slate-500 mt-1">{item.patient?.phone || "No phone"} · {item.doctor?.name || "Doctor not assigned"}{item.service?.name ? ` · ${item.service.name}` : ""}</div>
            {item.visit_reason && <div className="text-xs text-slate-600 mt-1 truncate">Reason: {item.visit_reason}</div>}
          </div>
          <div className="text-xs text-slate-500 lg:text-right min-w-28">{item.state === "waiting" ? `${item.waiting_minutes || 0} min waiting` : item.scheduled_at ? new Date(item.scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}</div>
          <span className={`text-xs font-bold border rounded-full px-2.5 py-1 ${STATE_STYLES[item.state] || STATE_STYLES.scheduled}`}>{STATE_LABELS[item.state] || item.state}</span>
          <div className="flex gap-2 lg:min-w-40 lg:justify-end">
            {item.state === "scheduled" && <button onClick={() => checkIn(item)} className="mg-btn-primary text-xs" data-testid={`checkin-${item.appointment_id}`}>Check in</button>}
            {isDoctor && ["scheduled", "waiting", "checked_in", "in_consultation"].includes(item.state) && (item.visit_id || item.appointment_id) && <button onClick={() => start(item)} className="mg-btn-primary text-xs" data-testid={`start-visit-${item.visit_id || item.appointment_id}`}><Play className="w-3.5 h-3.5" /> {item.state === "in_consultation" ? "Resume encounter" : "Start encounter"}</button>}
            {["clinical_complete","visit_complete"].includes(item.state)&&<div className="text-xs"><span>{!item.invoice_id?"Invoice not issued":item.invoice_balance>0?"Payment pending":item.invoice_status==="Draft"?"Invoice not issued (draft)":"Paid"}</span>{item.encounter_id&&<button className="block text-mg-medical mt-1" onClick={()=>navigate(`/${mode==="doctor"?"doctor":mode==="reception"?"reception":"clinic-admin"}/billing?encounter_id=${item.encounter_id}`)}>{item.invoice_id?"View billing":"Issue invoice"}</button>}</div>}
            {!isDoctor && item.state === "clinical_complete" && item.visit_id && <button disabled={completing === item.visit_id} onClick={() => complete(item)} className="mg-btn-primary text-xs" data-testid={`complete-visit-${item.visit_id}`}><CheckCircle2 className="w-3.5 h-3.5" /> {completing === item.visit_id ? "Completing…" : "Complete visit"}</button>}
          </div>
        </article>)}
      </div>}
    </section>
    {walkInOpen && <WalkInModal mode={mode} onClose={() => setWalkInOpen(false)} onCreated={() => { setWalkInOpen(false); load(); }} />}
    {starting && <StartEncounterModal value={starting} onChange={setStarting} onClose={() => setStarting(null)} onStarted={(encounter) => { setStarting(null); load(); navigate(`/doctor/encounter/${encounter.encounter_id}`); }} />}
  </div>;
}

function WalkInModal({ mode, onClose, onCreated }) {
  const [newPatient,setNewPatient]=useState(null);
  const [patientError,setPatientError]=useState("");
  const [patients, setPatients] = useState([]), [doctors, setDoctors] = useState([]), [services, setServices] = useState([]);
  const [form, setForm] = useState({ patient_id: "", doctor_id: "", service_id: "", visit_reason: "" }), [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get("/visits/options")
      .then(({ data }) => { setPatients(data.patients || []); setDoctors(data.doctors || []); setServices(data.services || []); })
      .catch(() => toast.error("Patient, doctor or service options could not be loaded"));
  }, []);
  const submit = async () => {
    if ((!form.patient_id && !newPatient) || (mode !== "doctor" && !form.doctor_id)) return toast.error("Choose a patient and doctor");
    if(busy)return;
    setBusy(true); setPatientError(""); try {
      let patientId=form.patient_id;
      if(newPatient){
        const {data:p}=await api.post("/clinic/patients-x",newPatient);
        patientId=p.patient_id;setPatients(current=>[...current,p]);setForm(current=>({...current,patient_id:patientId}));setNewPatient(null);
      }
      await api.post("/visits/walk-ins", { ...form, patient_id:patientId, doctor_id: form.doctor_id || undefined, service_id: form.service_id || undefined }); toast.success("Walk-in added to queue"); onCreated(); }
    catch (e) { const detail=e?.response?.data?.detail; const message=typeof detail==="string"?detail:(detail?.message||"Could not register. If this patient already exists, select their existing record.");setPatientError(message);toast.error(message); } finally { setBusy(false); }
  };
  return <Modal title="Register walk-in" onClose={onClose}>
    {patientError&&<p role="alert" className="text-red-700 mb-3">{patientError}</p>}
    <div className="flex gap-3 mb-3"><button type="button" className="mg-btn-secondary" onClick={()=>setNewPatient(null)}>Existing patient</button><button type="button" className="mg-btn-secondary" onClick={()=>setNewPatient({name:"",phone:"",gender:"Other"})}>Add new patient</button></div>
    {newPatient?<fieldset className="grid grid-cols-2 gap-3"><label>Name<input className="mg-input w-full" value={newPatient.name} onChange={e=>setNewPatient({...newPatient,name:e.target.value})}/></label><label>Mobile<input className="mg-input w-full" value={newPatient.phone} onChange={e=>setNewPatient({...newPatient,phone:e.target.value})}/></label><label>Gender<select className="mg-input w-full" value={newPatient.gender} onChange={e=>setNewPatient({...newPatient,gender:e.target.value})}>{["Male","Female","Other"].map(g=><option key={g}>{g}</option>)}</select></label></fieldset>:<PatientSearchSelect patients={patients} value={form.patient_id} onChange={patient_id => setForm({ ...form, patient_id })} required /> }
    {mode !== "doctor" && <label className="text-xs font-bold text-slate-600 block mt-3">Doctor<select className="mg-input w-full mt-1" value={form.doctor_id} onChange={e => setForm({ ...form, doctor_id: e.target.value })}><option value="">Choose doctor</option>{doctors.map(d => { const text = d.name || d.doctor_id; return <option key={d.doctor_id} value={d.doctor_id} label={text}>{text}</option>; })}</select></label>}
    <label className="text-xs font-bold text-slate-600 block mt-3">Service (optional)<select className="mg-input w-full mt-1" value={form.service_id} onChange={e => setForm({ ...form, service_id: e.target.value })}><option value="">No service selected</option>{services.map(s => { const text = s.name || s.service_id; return <option key={s.service_id} value={s.service_id} label={text}>{text}</option>; })}</select></label>
    <label className="text-xs font-bold text-slate-600 block mt-3">Visit reason<textarea className="mg-input w-full mt-1" rows={2} value={form.visit_reason} onChange={e => setForm({ ...form, visit_reason: e.target.value })} /></label>
    <div className="flex gap-2 mt-5"><button onClick={onClose} className="mg-btn-secondary flex-1">Cancel</button><button disabled={busy} onClick={submit} className="mg-btn-primary flex-1">{busy ? "Adding…" : "Add to queue"}</button></div>
  </Modal>;
}

function StartEncounterModal({ value, onChange, onClose, onStarted }) {
  const [busy, setBusy] = useState(false); const chains = value.options?.chains || [];
  const submit = async () => {
    if (value.options?.requires_decision && !value.decision) return toast.error("Choose new or continuing treatment");
    if (value.decision === "continue" && !value.chainId) return toast.error("Choose a treatment chain");
    if (value.decision === "start_new" && !value.title.trim()) return toast.error("Enter a title for the new treatment chain");
    setBusy(true); try {
      const chainPayload = { chain_decision: value.decision, treatment_chain_id: value.decision === "continue" ? value.chainId : undefined, chain_title: value.decision === "start_new" ? value.title : undefined, chain_main_problem: value.decision === "start_new" ? value.complaint : undefined, chief_complaint: value.complaint || undefined };
      const r = value.item.visit_id
        ? await api.post(`/visits/${value.item.visit_id}/start-encounter`, chainPayload)
        : await api.post("/encounters", { ...chainPayload, appointment_id: value.item.appointment_id, patient_id: value.item.patient_id, doctor_id: value.item.doctor_id });
      toast.success("Encounter ready"); onStarted(r.data.encounter || r.data);
    } catch (e) { toast.error(e?.response?.data?.detail?.message || e?.response?.data?.detail || "Encounter could not be started"); } finally { setBusy(false); }
  };
  return <Modal title={`Start encounter · ${value.item.patient?.name || "Patient"}`} onClose={onClose}>
    {chains.length > 0 && <div className="space-y-2"><p className="text-sm font-semibold text-mg-navy">Is this a new problem or continuing treatment?</p><label className="border rounded-xl p-3 flex gap-2"><input type="radio" checked={value.decision === "continue"} onChange={() => onChange({ ...value, decision: "continue" })} /> Continue an active treatment chain</label>{value.decision === "continue" && <select className="mg-input w-full" value={value.chainId} onChange={e => onChange({ ...value, chainId: e.target.value })}><option value="">Choose treatment chain</option>{chains.map(c => { const text = `${c.title} · ${c.last_encounter_at ? new Date(c.last_encounter_at).toLocaleDateString() : "No prior encounter"}`; return <option key={c.chain_id} value={c.chain_id} label={text}>{text}</option>; })}</select>}<label className="border rounded-xl p-3 flex gap-2"><input type="radio" checked={value.decision === "start_new"} onChange={() => onChange({ ...value, decision: "start_new" })} /> Start a new treatment chain</label></div>}
    {(!chains.length || value.decision === "start_new") && <label className="text-xs font-bold text-slate-600 block mt-3">{chains.length ? "New treatment title" : "Treatment title (optional)"}<input className="mg-input w-full mt-1" value={value.title} onChange={e => onChange({ ...value, title: e.target.value, decision: e.target.value ? "start_new" : "no_chain" })} placeholder="e.g. Back pain treatment" /></label>}
    <label className="text-xs font-bold text-slate-600 block mt-3">Visit reason / chief complaint<textarea className="mg-input w-full mt-1" rows={3} value={value.complaint} onChange={e => onChange({ ...value, complaint: e.target.value })} /></label>
    <div className="flex gap-2 mt-5"><button onClick={onClose} className="mg-btn-secondary flex-1">Cancel</button><button disabled={busy} onClick={submit} className="mg-btn-primary flex-1"><Play className="w-4 h-4" /> {busy ? "Starting…" : "Start encounter"}</button></div>
  </Modal>;
}

function Modal({ title, onClose, children }) {
  return <div className="fixed inset-0 z-50 bg-slate-950/55 p-4 flex items-center justify-center" role="dialog" aria-modal="true" aria-label={title}><div className="bg-white rounded-2xl shadow-2xl w-full max-w-xl max-h-[90vh] overflow-y-auto p-6"><div className="flex items-center justify-between mb-5"><h3 className="text-lg font-extrabold text-mg-navy">{title}</h3><button onClick={onClose} aria-label="Close" className="p-2 text-slate-400 hover:text-slate-700"><X className="w-5 h-5" /></button></div>{children}</div></div>;
}
