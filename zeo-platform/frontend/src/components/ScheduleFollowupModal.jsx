import React, { useEffect, useState } from "react";
import api, { apiErrorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { toast } from "sonner";
import { PatientSearchSelect } from "./PatientSearchSelect";
import { AppointmentSlotPicker } from "./AppointmentSlotPicker";
import { doctorOffersService, effectiveBookingPrice, normalizeBookingService } from "../lib/bookingOptions";

export function ScheduleFollowupModal({ patient, doctorId = "", encounterId = null, chainId = null, onClose, onSaved }) {
  const { user } = useAuth();
  const [options, setOptions] = useState({ patients: [], doctors: [], services: [], doctor_services: [] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reminderOnly, setReminderOnly] = useState(false);
  const [dueDate, setDueDate] = useState("");
  const [form, setForm] = useState({ patient_id: patient?.patient_id || "", doctor_id: doctorId,
    service_id: "", consultation_mode: "", reason: "", priority: "normal", notes: "", confirmed: false, confirmation_channel: "in_person" });
  const [slot, setSlot] = useState(null);
  useEffect(() => {
    let active = true;
    api.get("/visits/options").then(({ data }) => {
      if (!active) return;
      setOptions({ ...data, services: (data.services || []).map(normalizeBookingService) });
      if (data.doctors?.length === 1) setForm(f => ({ ...f, doctor_id: data.doctors[0].doctor_id }));
    }).catch(e => { if (active) setError(apiErrorMessage(e, "Unable to load booking options")); });
    return () => { active = false; };
  }, []);
  const services = options.services.filter(s => doctorOffersService(options.doctor_services, form.doctor_id, s.service_id));
  const service = services.find(s => s.service_id === form.service_id);
  const ready = !error && form.patient_id && form.doctor_id && form.reason.trim() && (reminderOnly ? dueDate :
    form.service_id && slot && form.confirmed && (service?.service_mode !== "hybrid" || form.consultation_mode));
  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      const result = await api.post("/clinic/followups-x", {
        patient_id: form.patient_id, doctor_id: form.doctor_id, service_id: form.service_id,
        appointment_datetime: reminderOnly ? null : slot.start, due_date: reminderOnly ? dueDate : null,
        consultation_mode: reminderOnly ? null : form.consultation_mode || null,
        reason: form.reason, priority: form.priority, notes: form.notes,
        source_encounter_id: encounterId, treatment_chain_id: chainId,
        patient_confirmed: !reminderOnly, confirmation_channel: form.confirmation_channel,
      });
      toast.success(reminderOnly ? "Unconfirmed reminder saved. No appointment slot reserved." : "Follow-up appointment scheduled on the calendar");
      onSaved(result.data);
    } catch (e) {
      setSlot(null);
      toast.error(apiErrorMessage(e, "Could not book this follow-up; choose an available slot again"));
    } finally { setBusy(false); }
  };
  return <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Schedule follow-up">
    <div className="bg-white rounded-2xl p-6 max-w-lg w-full max-h-[90vh] overflow-y-auto">
      <h3 className="font-bold text-mg-navy text-lg mb-2">Schedule follow-up</h3>
      <label className="text-sm block mb-3">Follow-up type<select className="mg-input w-full" value={reminderOnly ? "reminder" : "booking"} onChange={e => { setReminderOnly(e.target.value === "reminder"); setSlot(null); setForm(f => ({ ...f, confirmed: false })); }}><option value="booking">Confirmed appointment</option><option value="reminder">Unconfirmed reminder — no slot reserved</option></select></label>
      <p className="text-sm text-slate-500 mb-4">{reminderOnly ? "Save a reminder date. After patient confirmation, choose an available slot from the follow-up page." : "Choose an available doctor slot. Saving reserves an appointment on the calendar and keeps the treatment history linked."}</p>
      {reminderOnly && <label className="text-sm block mb-3">Reminder due date<input className="mg-input w-full" type="date" value={dueDate} onChange={e => setDueDate(e.target.value)} /></label>}
      {error && <p role="alert" className="text-red-600">{error}</p>}
      <div className="space-y-3">
        {patient ? <p className="font-semibold">Patient: {patient.name || options.patients.find(p => p.patient_id === patient.patient_id)?.name || "Selected patient"}</p>
          : <PatientSearchSelect patients={options.patients} value={form.patient_id} onChange={patient_id => setForm({ ...form, patient_id, confirmed: false })} testid="fu-create-patient-search" />}
        <label className="text-sm block">Doctor<select className="mg-input w-full" value={form.doctor_id} onChange={e => { setSlot(null); setForm({ ...form, doctor_id: e.target.value, service_id: "", confirmed: false }); }} data-testid="fu-create-doctor">
          <option value="">Choose doctor</option>{options.doctors.map(d => <option key={d.doctor_id} value={d.doctor_id}>{d.name}</option>)}
        </select></label>
        <label className="text-sm block">Service<select className="mg-input w-full" value={form.service_id} disabled={!form.doctor_id} onChange={e => { setSlot(null); setForm({ ...form, service_id: e.target.value, consultation_mode: "", confirmed: false }); }}>
          <option value="">Choose service</option>{services.map(s => <option key={s.service_id} value={s.service_id}>{s.name} — ₹{effectiveBookingPrice(services, options.doctor_services, form.doctor_id, s.service_id)}</option>)}
        </select></label>
        {form.doctor_id && services.length === 0 && <p role="alert">No services assigned to this doctor. Ask the clinic administrator to configure them.</p>}
        {service?.service_mode === "hybrid" && <label className="block text-sm">Consultation type<select className="mg-input w-full" value={form.consultation_mode} onChange={e => setForm({ ...form, consultation_mode: e.target.value })}><option value="">Choose type</option><option value="in_person">In person</option><option value="online">Online</option></select></label>}
        {!reminderOnly && form.service_id && <AppointmentSlotPicker clinicId={user?.clinic_id} doctorId={form.doctor_id} serviceId={form.service_id} onSelect={selected => { setSlot(selected); setForm(f => ({ ...f, confirmed: false })); }} />}
        {slot && <p className="font-semibold text-emerald-700">Selected: {slot.local_start?.replace("T", " ").slice(0, 16)} ({slot.timezone})</p>}
        <label className="text-sm block">Reason<input className="mg-input w-full" value={form.reason} onChange={e => setForm({ ...form, reason: e.target.value })} data-testid="fu-create-reason" /></label>
        <label className="text-sm block">Priority<select className="mg-input w-full" value={form.priority} onChange={e => setForm({ ...form, priority: e.target.value })}>{["low", "normal", "high", "urgent"].map(p => <option key={p}>{p}</option>)}</select></label>
        <textarea className="mg-input w-full" placeholder="Notes (optional)" value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} />
        <label className="text-sm block">Agreement received by<select className="mg-input w-full" value={form.confirmation_channel} onChange={e => setForm({ ...form, confirmation_channel: e.target.value })}>{["in_person", "phone", "sms", "whatsapp", "email"].map(c => <option key={c} value={c}>{c.replace("_", " ")}</option>)}</select></label>
        {!reminderOnly && <label className="flex gap-2 text-sm"><input type="checkbox" checked={form.confirmed} disabled={!slot} onChange={e => setForm({ ...form, confirmed: e.target.checked })} />The patient has agreed to this selected slot.</label>}
      </div>
      <div className="flex gap-2 mt-5"><button className="mg-btn-secondary flex-1" disabled={busy} onClick={onClose}>Cancel</button><button className="mg-btn-primary flex-1" disabled={!ready || busy} onClick={submit} data-testid="fu-create-submit">{busy ? "Saving…" : reminderOnly ? "Save reminder" : "Book follow-up"}</button></div>
    </div>
  </div>;
}
