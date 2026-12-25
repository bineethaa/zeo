import {filterAppointments,emptyAppointmentFilters} from "./AppointmentFilters";
test("combined patient appointment filters isolate clinic, doctor, status and dates",()=>{
 const rows=[{clinic_id:"a",doctor_id:"d",status:"Confirmed",appointment_datetime:"2026-09-03T10:00:00Z"},{clinic_id:"b",doctor_id:"d",status:"Confirmed",appointment_datetime:"2026-09-03T10:00:00Z"}];
 expect(filterAppointments(rows,{...emptyAppointmentFilters,clinic:"a",doctor:"d",status:"Confirmed",from:"2026-09-03",to:"2026-09-03"})).toEqual([rows[0]]);
 expect(filterAppointments(rows,{...emptyAppointmentFilters,from:"2026-09-04"})).toEqual([]);
});
