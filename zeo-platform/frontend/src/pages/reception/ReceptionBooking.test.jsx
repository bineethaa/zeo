import React, {act} from "react";
import {createRoot} from "react-dom/client";
import {ReceptionBook, links} from "./ReceptionPages";
import api from "../../lib/api";
jest.mock("../../lib/api",()=>({__esModule:true,default:{get:jest.fn(),post:jest.fn()},apiErrorMessage:()=>"Error"}));
jest.mock("../../lib/auth",()=>({useAuth:()=>({user:{role:"receptionist",clinic_id:"clinic"}})}));
jest.mock("../../components/DashboardLayout",()=>({DashboardLayout:({children})=><div>{children}</div>}));
jest.mock("../../components/AppointmentSlotPicker",()=>({SlotRescheduleModal:()=>null,AppointmentSlotPicker:({clinicId,onSelect})=><button data-testid="available-slot" data-clinic={clinicId} onClick={()=>onSelect({start:"2099-01-01T10:00:00Z"})}>10:00</button>}));
jest.mock("../../components/PatientSearchSelect",()=>({PatientSearchSelect:({patients,onChange})=><button data-testid="choose-patient" onClick={()=>onChange(patients[0].patient_id)}>Choose patient</button>}));
jest.mock("../../components/ClinicBillingWorkspace",()=>({ClinicBillingWorkspace:()=>null}));
jest.mock("../../components/VisitTodayWorkspace",()=>({VisitTodayWorkspace:()=>null}));
global.IS_REACT_ACT_ENVIRONMENT=true;

test("reception gets slots from active clinic even when doctors omit clinic_id, and can book",async()=>{
 api.get.mockResolvedValue({data:{patients:[{patient_id:"p",name:"Patient"}],doctors:[{doctor_id:"d",name:"Doctor"}],services:[{service_id:"s",name:"Consultation",price:600}],doctor_services:[{doctor_id:"d",service_id:"s"}]}});
 api.post.mockResolvedValue({data:{appointment_id:"new"}});
 const host=document.createElement("div");document.body.appendChild(host);const root=createRoot(host);
 await act(async()=>root.render(<ReceptionBook/>));
 expect(api.get).toHaveBeenCalledWith("/visits/options");expect(api.get).not.toHaveBeenCalledWith("/clinic/patients");
 const select=async(id,value)=>{await act(async()=>{const el=host.querySelector(`[data-testid="${id}"]`);el.value=value;el.dispatchEvent(new Event("change",{bubbles:true}));});};
 await select("book-service","s");await select("book-doctor","d");
 expect(host.querySelector('[data-testid="available-slot"]').dataset.clinic).toBe("clinic");
 await act(async()=>host.querySelector('[data-testid="choose-patient"]').click());
 await act(async()=>host.querySelector('[data-testid="available-slot"]').click());
 await act(async()=>host.querySelector('[data-testid="book-submit"]').click());
 expect(api.post).toHaveBeenCalledWith("/appointments",expect.objectContaining({patient_id:"p",doctor_id:"d",service_id:"s",appointment_datetime:"2099-01-01T10:00:00Z"}));
 await act(async()=>root.unmount());host.remove();
});

test("reception has one front desk entry",()=>{
 expect(links.filter(l=>["/reception","/reception/queue"].includes(l.to))).toHaveLength(1);
});
