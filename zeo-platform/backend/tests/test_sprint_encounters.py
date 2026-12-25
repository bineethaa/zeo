import pytest
from httpx import AsyncClient
import uuid

@pytest.mark.asyncio
async def test_full_encounter_workflow(async_client: AsyncClient, clinic_admin_token: str, super_admin_token: str, db):
    headers = {"Authorization": f"Bearer {clinic_admin_token}"}
    
    # 1. Create Patient
    p_resp = await async_client.post("/api/clinic/patients", json={
        "name": "Test Workflow Patient",
        "phone": "9998887776",
        "gender": "Male"
    }, headers=headers)
    assert p_resp.status_code == 200
    patient_id = p_resp.json()["patient_id"]
    
    # 2. Create Doctor
    d_resp = await async_client.post("/api/clinic/doctors", json={
        "name": "Dr. Workflow Test",
        "phone": "1231231234",
        "specialization": "General"
    }, headers=headers)
    assert d_resp.status_code == 200
    doctor_id = d_resp.json()["doctor_id"]
    
    # 3. Create Appointment
    a_resp = await async_client.post("/api/appointments", json={
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "service_id": "srv_test",
        "appointment_datetime": "2026-10-10T10:00:00Z"
    }, headers=headers)
    assert a_resp.status_code == 200
    appt_id = a_resp.json()["appointment_id"]
    
    # 4. Reception Check-In -> Creates Encounter
    c_resp = await async_client.post(f"/api/clinic/appointments-x/{appt_id}/check-in", headers=headers)
    assert c_resp.status_code == 200
    
    # Verify Encounter created
    enc_db = await db.encounters.find_one({"appointment_id": appt_id})
    assert enc_db is not None
    assert enc_db["status"] == "waiting_for_doctor"
    encounter_id = enc_db["encounter_id"]
    
    # 5. Doctor Opens Encounter (Starts it via POST idempotent)
    e_resp = await async_client.post("/api/encounters", json={
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "appointment_id": appt_id
    }, headers=headers)
    assert e_resp.status_code == 200
    assert e_resp.json()["encounter_id"] == encounter_id
    
    # Status should be in_consultation
    enc_db_2 = await db.encounters.find_one({"encounter_id": encounter_id})
    assert enc_db_2["status"] == "in_consultation"
    
    # 6. Doctor Closes Encounter and creates Treatment Chain
    tc_resp = await async_client.post("/api/treatment-chains", json={
        "patient_id": patient_id,
        "primary_doctor_id": doctor_id,
        "title": "Test Chain",
        "main_problem": "Headache"
    }, headers=headers)
    chain_id = tc_resp.json()["chain_id"]
    
    patch_resp = await async_client.patch(f"/api/encounters/{encounter_id}", json={
        "status": "Completed",
        "treatment_chain_id": chain_id,
        "chief_complaint": "Bad headache"
    }, headers=headers)
    assert patch_resp.status_code == 200
    
    enc_db_3 = await db.encounters.find_one({"encounter_id": encounter_id})
    assert enc_db_3["status"] == "Completed"
    assert enc_db_3["treatment_chain_id"] == chain_id
    
    # 7. Receptionist bills (Create Invoice)
    inv_resp = await async_client.post("/api/billing/invoices", json={
        "patient_id": patient_id,
        "appointment_id": appt_id,
        "encounter_id": encounter_id,
        "items": [{"description": "Consultation", "quantity": 1, "unit_price": 500}]
    }, headers=headers)
    assert inv_resp.status_code == 200
    inv_id = inv_resp.json()["invoice_id"]
    
    appt_db = await db.appointments.find_one({"appointment_id": appt_id})
    assert appt_db["invoice_id"] == inv_id
    assert appt_db["payment_status"] == "Pending"
    
    # 8. Receptionist collects payment
    pay_resp = await async_client.post(f"/api/billing/invoices/{inv_id}/payments", json={
        "amount": 500,
        "method": "Cash"
    }, headers=headers)
    assert pay_resp.status_code == 200
    
    appt_db_2 = await db.appointments.find_one({"appointment_id": appt_id})
    assert appt_db_2["payment_status"] == "Paid"
    
    # 9. Super Admin checks clinic encounters
    sa_headers = {"Authorization": f"Bearer {super_admin_token}"}
    clinic_id = appt_db_2["clinic_id"]
    sa_resp = await async_client.get(f"/api/admin/encounters?clinic_id={clinic_id}", headers=sa_headers)
    assert sa_resp.status_code == 200
    assert any(e["encounter_id"] == encounter_id for e in sa_resp.json())
