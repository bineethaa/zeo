import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from booking_integrity import insert_appointment
from routes import patients_module_routes as patients, appointment_routes as appointments, visit_routes as visits


class Cursor:
    def __init__(self, rows): self.rows=rows
    def sort(self,*args): return self
    def limit(self,*args): return self
    async def to_list(self,*args): return deepcopy(self.rows)


def match(row, query):
    for key,value in query.items():
        if key=='$or':
            if not any(match(row,q) for q in value): return False
        elif isinstance(value,dict):
            if '$in' in value and row.get(key) not in value['$in']: return False
            if '$nin' in value and row.get(key) in value['$nin']: return False
        elif row.get(key)!=value: return False
    return True


class Collection:
    def __init__(self,rows=()): self.rows=list(rows)
    def find(self,query,*args): return Cursor([r for r in self.rows if match(r,query)])
    async def find_one(self,query,*args,**kwargs):
        rows=await self.find(query).to_list(None)
        return rows[0] if rows else None
    async def insert_one(self,row):
        if '_id' in row and any(r.get('_id')==row['_id'] for r in self.rows): raise DuplicateKeyError('duplicate')
        self.rows.append(deepcopy(row))
        await asyncio.sleep(0)
    async def delete_one(self,query): self.rows[:]=[r for r in self.rows if not match(r,query)]


def database(rows=()): return SimpleNamespace(appointments=Collection(rows),booking_locks=Collection(),visits=Collection(),doctor_blocked_slots=Collection())
def appointment(**changes):
    return dict(appointment_id='a',clinic_id='clinic',patient_id='p',doctor_id='d',appointment_datetime='2099-01-01T10:00:00+00:00',duration_minutes=30,status='Confirmed',**changes)


@pytest.mark.asyncio
async def test_patient_overlap_across_doctors_rejected_and_locks_released():
    a=appointment(); db=database([a]); b={**a,'appointment_id':'b','doctor_id':'other','appointment_datetime':'2099-01-01T10:15:00+00:00'}
    with pytest.raises(HTTPException) as exc: await insert_appointment(db,b)
    assert exc.value.status_code==409 and len(db.appointments.rows)==1 and not db.booking_locks.rows


@pytest.mark.asyncio
async def test_adjacent_patient_appointments_allowed():
    a=appointment();db=database([a]);b={**a,'appointment_id':'b','doctor_id':'other','appointment_datetime':'2099-01-01T10:30:00+00:00'}
    await insert_appointment(db,b)
    assert len(db.appointments.rows)==2


@pytest.mark.asyncio
async def test_simultaneous_patient_bookings_only_one_wins():
    db=database(); a=appointment();b={**a,'appointment_id':'b','doctor_id':'other'}
    results=await asyncio.gather(insert_appointment(db,a),insert_appointment(db,b),return_exceptions=True)
    assert len(db.appointments.rows)==1 and sum(isinstance(r,HTTPException) for r in results)==1
    assert not db.booking_locks.rows


@pytest.mark.asyncio
async def test_doctor_slot_cannot_be_double_booked_by_different_patients():
    a=appointment();db=database([a])
    with pytest.raises(HTTPException): await insert_appointment(db,{**a,'patient_id':'another'})


@pytest.mark.asyncio
async def test_cancelled_booking_does_not_block_replacement():
    a=appointment();db=database([{**a,'status':'Cancelled'}]);await insert_appointment(db,{**a,'appointment_id':'new'})
    assert len(db.appointments.rows)==2


@pytest.mark.asyncio
async def test_booking_in_other_clinic_does_not_block_patient():
    a=appointment();db=database([a]);await insert_appointment(db,{**a,'appointment_id':'new','clinic_id':'other','doctor_id':'other'})
    assert len(db.appointments.rows)==2


@pytest.mark.asyncio
async def test_portal_list_uses_all_verified_patient_links_only(monkeypatch):
    a=appointment();b={**a,'appointment_id':'b','clinic_id':'second','patient_id':'p2'}
    db=database([a,b,{**a,'appointment_id':'foreign','patient_id':'someone'}])
    db.patients=Collection([{'patient_id':'p','clinic_id':'clinic','user_id':'u','name':'Patient'}, {'patient_id':'p2','clinic_id':'second','user_id':'u','name':'Patient'}])
    db.doctors=Collection();db.services=Collection();db.clinics=Collection()
    monkeypatch.setattr(appointments,'db',db);monkeypatch.setattr(appointments,'doctor_self_filter',AsyncMock(return_value={}))
    rows=await appointments.list_appointments(user={'role':'patient','user_id':'u'})
    assert {r['appointment_id'] for r in rows}=={'a','b'}
    with pytest.raises(HTTPException): await appointments.list_appointments(patient_id='someone',user={'role':'patient','user_id':'u'})


@pytest.mark.asyncio
async def test_vitals_read_from_encounter_without_copying_private_fields(monkeypatch):
    db=SimpleNamespace(patient_vitals=Collection(),encounters=Collection([{'patient_id':'p','clinic_id':'clinic','encounter_id':'e','created_at':'2026-01-01','vitals':{'bp':'120/80','temp':98.6,'pulse':72,'respiration':16,'spo2':99,'height':170,'weight':70},'internal_notes':'SECRET'}]))
    monkeypatch.setattr(patients,'db',db)
    rows=await patients.patient_vital_history('p','clinic')
    assert rows[0]['blood_pressure']=='120/80' and rows[0]['temperature']==98.6
    assert rows[0]['respiratory_rate']==16 and 'internal_notes' not in rows[0]


@pytest.mark.asyncio
async def test_patient360_invoices_convert_minor_units_and_hide_drafts(monkeypatch):
    from routes import billing_routes
    db=SimpleNamespace(invoices=Collection([{'patient_id':'p','clinic_id':'clinic','status':'Issued','currency':'INR','total_minor':60000,'paid_minor':10000,'balance_minor':50000}, {'patient_id':'p','clinic_id':'clinic','status':'Draft','currency':'INR','total_minor':90000}]))
    monkeypatch.setattr(patients,'db',db);monkeypatch.setattr(patients,'resolve_patient_read_scope',AsyncMock(return_value=('p','clinic',{'patient_id':'p','clinic_id':'clinic'})))
    monkeypatch.setattr(billing_routes,'_enrich_invoice_display',AsyncMock(side_effect=lambda rows:rows))
    rows=await patients.get_patient_invoices('me',{'role':'patient'})
    assert len(rows)==1 and rows[0]['total']==600 and rows[0]['balance_amount']==500


@pytest.mark.asyncio
async def test_walkin_cannot_switch_doctor_while_patient_is_active(monkeypatch):
    db=SimpleNamespace(patients=Collection([{'patient_id':'p','clinic_id':'clinic'}]),doctors=Collection([{'doctor_id':'d2','clinic_id':'clinic'}]),visits=Collection([{'clinic_id':'clinic','patient_id':'p','doctor_id':'d1','state':'in_consultation'}]),booking_locks=Collection())
    monkeypatch.setattr(visits,'db',db);monkeypatch.setattr(visits,'_validate_scope',AsyncMock(return_value=None))
    with pytest.raises(HTTPException) as exc: await visits.register_walk_in(visits.WalkInInput(patient_id='p',doctor_id='d2'),{'clinic_id':'clinic','role':'receptionist'})
    assert exc.value.status_code==409 and len(db.visits.rows)==1


@pytest.mark.asyncio
async def test_checkin_rejects_another_active_visit_before_creating_encounter(monkeypatch):
    a=appointment(); db=database([a])
    db.visits=Collection([{'clinic_id':'clinic','patient_id':'p','doctor_id':'other','state':'waiting'}])
    monkeypatch.setattr(visits,'db',db)
    create=AsyncMock(); monkeypatch.setattr(visits,'_check_in_locked',create)
    with pytest.raises(HTTPException) as exc:
        await visits.check_in_with_patient_lock(a,{'user_id':'reception'})
    assert exc.value.status_code==409
    create.assert_not_awaited()
    assert not db.booking_locks.rows


@pytest.mark.asyncio
async def test_checkin_resumes_same_appointment(monkeypatch):
    a=appointment(); db=database([a])
    db.visits=Collection([{'clinic_id':'clinic','patient_id':'p','appointment_id':'a','state':'waiting'}])
    monkeypatch.setattr(visits,'db',db)
    create=AsyncMock(return_value={'resumed':True}); monkeypatch.setattr(visits,'_check_in_locked',create)
    result=await visits.check_in_with_patient_lock(a,{'user_id':'reception'})
    assert result['resumed'] and not db.booking_locks.rows
