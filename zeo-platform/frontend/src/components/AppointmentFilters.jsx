import React from "react";

export const emptyAppointmentFilters = {clinic:"",doctor:"",status:"",from:"",to:""};
export function filterAppointments(rows, filters) {
  return rows.filter(row=>{
    const day=String(row.appointment_datetime||"").slice(0,10);
    return (!filters.clinic||row.clinic_id===filters.clinic)&&(!filters.doctor||row.doctor_id===filters.doctor)&&(!filters.status||row.status===filters.status)&&(!filters.from||day>=filters.from)&&(!filters.to||day<=filters.to);
  });
}
export function AppointmentFilters({rows,value,onChange}) {
  const change=(key,v)=>onChange({...value,[key]:v});
  const clinics=[...new Map(rows.map(r=>[r.clinic_id,r.clinic?.name||r.clinic_name||"Clinic"])).entries()];
  const doctors=[...new Map(rows.map(r=>[r.doctor_id,r.doctor?.name||r.doctor_name||"Doctor"])).entries()];
  return <div className="mg-card mb-4 grid sm:grid-cols-2 lg:grid-cols-6 gap-3" aria-label="Appointment filters">
    <label className="text-xs">Clinic<select className="mg-input w-full" value={value.clinic} onChange={e=>change("clinic",e.target.value)}><option value="">All clinics</option>{clinics.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
    <label className="text-xs">Doctor<select className="mg-input w-full" value={value.doctor} onChange={e=>change("doctor",e.target.value)}><option value="">All doctors</option>{doctors.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
    <label className="text-xs">Status<select className="mg-input w-full" value={value.status} onChange={e=>change("status",e.target.value)}><option value="">All statuses</option>{[...new Set(rows.map(r=>r.status))].map(s=><option key={s}>{s}</option>)}</select></label>
    <label className="text-xs">From<input className="mg-input w-full" type="date" value={value.from} onChange={e=>change("from",e.target.value)}/></label>
    <label className="text-xs">To<input className="mg-input w-full" type="date" value={value.to} onChange={e=>change("to",e.target.value)}/></label>
    <button className="mg-btn-secondary self-end" onClick={()=>onChange(emptyAppointmentFilters)}>Clear filters</button>
  </div>;
}
