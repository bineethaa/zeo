"""Opt-in HTTP acceptance against an isolated local server and Mongo database.
BLOCKS_TEST_API and BLOCKS_TEST_MONGO must be set explicitly.
"""
import os
import uuid
from datetime import datetime, timedelta, timezone
import pytest
import requests
from pymongo import MongoClient
from auth import hash_password

@pytest.fixture
def clinic():
    api, mongo = os.getenv('BLOCKS_TEST_API'), os.getenv('BLOCKS_TEST_MONGO')
    if not api or not mongo:
        pytest.skip('Explicit isolated Block Slots test server required')
    client = MongoClient(mongo)
    db = client['medigenie_blocks_test']
    suffix = uuid.uuid4().hex[:10]
    cid, did, sid = ['blocks_' + x + suffix for x in ('c', 'd', 's')]
    db.clinics.insert_one(dict(clinic_id=cid, organization_id=cid, branch_code=cid, name='Block QA', slug=cid, timezone='UTC', status='active', online_booking_enabled=True))
    users = {}
    for role in ('clinic_admin', 'doctor', 'patient'):
        uid = role + suffix
        email = uid + '@example.com'
        db.users.insert_one(dict(user_id=uid, email=email, name='Block QA '+role, role=role, clinic_id=cid, status='active', email_verified=True, password_hash=hash_password('Blocks@Test2026!')))
        r = requests.post(api+'/auth/login', json=dict(email=email, password='Blocks@Test2026!'), timeout=15)
        assert r.status_code == 200, r.text
        users[role] = {'Authorization': 'Bearer '+r.json()['token']}
    db.doctors.insert_one(dict(doctor_id=did, user_id='doctor'+suffix, clinic_id=cid, name='Doctor Block QA', status='active', online_booking_enabled=True))
    db.services.insert_one(dict(service_id=sid, clinic_id=cid, name='Block QA consultation', duration_minutes=30, price=100, status='active', online_booking_enabled=True))
    db.doctor_services.insert_one(dict(doctor_service_id=sid, doctor_id=did, clinic_id=cid, service_id=sid, status='active'))
    day = (datetime.now(timezone.utc)+timedelta(days=5)).date()
    for dow in range(7):
        db.doctor_schedules.insert_one(dict(schedule_id=f'{did}_{dow}', clinic_id=cid, doctor_id=did, day_of_week=dow, is_working_day=True, periods=[dict(start_time='09:00', end_time='17:00')]))
    for i in range(4):
        db.patients.insert_one(dict(patient_id=f'{cid}_p{i}', clinic_id=cid, name=f'Block QA patient {i}', user_id='patient'+suffix if i == 0 else None, phone=f'99000{suffix[:5]}{i}', status='Active'))
    ctx = dict(api=api, db=db, cid=cid, did=did, sid=sid, day=day.isoformat(), users=users, base=f'{api}/clinic/doctors-x/{did}/blocked-slots')
    try:
        yield ctx
    finally:
        for name in db.list_collection_names():
            db[name].delete_many({'clinic_id': cid})
        db.users.delete_many({'user_id': {'$in': [r+suffix for r in users]}})
        client.close()


def call(c, method, path, role='clinic_admin', **kwargs):
    return requests.request(method, c['api']+path, headers=c['users'][role], timeout=20, **kwargs)


def block(c, start='10:00', end='11:00', **extra):
    return dict(start_datetime=c['day']+'T'+start+':00+00:00', end_datetime=c['day']+'T'+end+':00+00:00', **extra)


def appointment(c, time='10:00', i=0):
    return dict(appointment_id=f"{c['cid']}_a{i}", clinic_id=c['cid'], doctor_id=c['did'], service_id=c['sid'], patient_id=f"{c['cid']}_p{i}", appointment_datetime=c['day']+'T'+time+':00+00:00', duration_minutes=30, status='Confirmed')


def slots(c):
    r = requests.get(c['api']+'/appointments/slots', params=dict(clinic_id=c['cid'], doctor_id=c['did'], service_id=c['sid'], date=c['day']), timeout=15)
    assert r.status_code == 200, r.text
    return r.json()['slots']


def test_admin_preview_keep_patient_rejection_remove_and_audit(clinic):
    c=clinic; old=appointment(c); c['db'].appointments.insert_one(old.copy())
    path=f"/clinic/doctors-x/{c['did']}/blocked-slots"
    r=call(c,'POST',path+'/preview',json=block(c)); assert r.status_code==200,r.text
    assert r.json()['appointments'][0]['patient_name']=='Block QA patient 0'
    r=call(c,'POST',path,json=block(c)); assert r.status_code==409,r.text
    r=call(c,'POST',path,json=block(c,keep_existing=True,acknowledged_appointment_ids=[])); assert r.status_code==409
    r=call(c,'POST',path,json=block(c,keep_existing=True,acknowledged_appointment_ids=[old['appointment_id']])); assert r.status_code==200,r.text
    bid=r.json()['block_id']
    assert c['db'].appointments.find_one({'appointment_id':old['appointment_id']})['status']=='Confirmed'
    assert all(not ('10:00' <= s['start'][11:16] < '11:00') for s in slots(c))
    r=call(c,'POST',path,json=block(c,'10:45','11:30')); assert r.status_code==409
    # A patient who selected before the block cannot confirm it through the public booking path.
    r=call(c,'POST','/appointments/public/book',role='patient',params={'slug':c['cid']},json=dict(doctor_id=c['did'],service_id=c['sid'],appointment_datetime=c['day']+'T10:30:00+00:00',patient_name='QA patient',patient_phone='9999999901',consent=True))
    assert r.status_code==409,r.text
    r=call(c,'DELETE',path+'/'+bid); assert r.status_code==200,r.text
    assert any(s['start'][11:16]=='10:30' for s in slots(c))
    r=call(c,'POST','/appointments/public/book',role='patient',params={'slug':c['cid']},json=dict(doctor_id=c['did'],service_id=c['sid'],appointment_datetime=c['day']+'T10:30:00+00:00',patient_name='QA patient',patient_phone='9999999901',consent=True))
    assert r.status_code==200,r.text
    audit=c['db'].audit_logs.find_one({'entity_id':bid,'action':'doctor_block_slot_remove'})
    assert audit and audit['metadata']['start_datetime']==block(c)['start_datetime']


def test_doctor_reschedule_cancel_then_block(clinic):
    c=clinic; path='/clinic/doctors-x/me/blocked-slots'
    a,b=appointment(c),appointment(c,'10:30',1)
    c['db'].appointments.insert_many([a.copy(),b.copy()])
    r=call(c,'POST',path+'/preview',role='doctor',json=block(c)); assert r.status_code==200,r.text
    assert len(r.json()['appointments'])==2
    # Both appointment replacement and cancellation use the normal permission-checked flows.
    new=c['day']+'T11:00:00+00:00'
    r=call(c,'POST',f"/clinic/appointments-x/{a['appointment_id']}/reschedule",role='doctor',json=dict(new_datetime=new,reason='Surgery')); assert r.status_code==200,r.text
    saved=c['db'].appointments.find_one({'appointment_id':a['appointment_id']})
    assert saved['status']=='Rescheduled' and saved['replacement_appointment_id']==r.json()['appointment_id']
    r=call(c,'POST',path+'/cancel-appointment',role='doctor',json=block(c,reason='Surgery',appointment_id=b['appointment_id'])); assert r.status_code==200,r.text
    r=call(c,'POST',path,role='doctor',json=block(c,event_type='surgery')); assert r.status_code==200,r.text
    assert r.json()['kept_appointment_ids']==[]
    assert not any(s['start'][11:16] in ('10:00','10:30','11:00') for s in slots(c))
    r=call(c,'POST',path,role='patient',json=block(c,'12:00','13:00')); assert r.status_code==403,r.text


def test_validation_offsets_new_conflict_and_tenant_scope(clinic):
    c=clinic; path=f"/clinic/doctors-x/{c['did']}/blocked-slots"
    for payload in (dict(start_datetime='bad',end_datetime='bad'), block(c,'11:00','10:00'), dict(start_datetime='2000-01-01T10:00:00Z',end_datetime='2000-01-01T11:00:00Z'),dict(start_datetime=c['day']+'T10:00',end_datetime=c['day']+'T11:00')):
        r=call(c,'POST',path,json=payload); assert r.status_code in (400,422),r.text
    r=call(c,'POST',path+'/preview',json=block(c)); assert r.status_code==200
    old=appointment(c);c['db'].appointments.insert_one(old.copy())
    r=call(c,'POST',path,json=block(c)); assert r.status_code==409 and len(r.json()['detail']['appointments'])==1
    # A legacy offset block crossing the requested slot still excludes it.
    c['db'].doctor_blocked_slots.insert_one(dict(clinic_id=c['cid'],doctor_id=c['did'],block_id='legacy'+c['cid'],start_datetime=c['day']+'T16:45:00+05:30',end_datetime=c['day']+'T17:15:00+05:30'))
    assert not any(s['start'][11:16] in ('11:00','11:30') for s in slots(c))
    r=call(c,'POST',path,json=block(c,'11:00','12:00')); assert r.status_code==409
    r=call(c,'POST','/clinic/doctors-x/foreign/blocked-slots/preview',json=block(c)); assert r.status_code==404



def test_multi_day_and_more_than_fifty_legacy_blocks(clinic):
    c=clinic; path=f"/clinic/doctors-x/{c['did']}/blocked-slots"
    # Fifty irrelevant older records must never hide an applicable block.
    for i in range(51):
        c['db'].doctor_blocked_slots.insert_one(dict(clinic_id=c['cid'],doctor_id=c['did'],block_id=f"old_{c['cid']}_{i}",start_datetime='2020-01-01T10:00:00Z',end_datetime='2020-01-01T11:00:00Z'))
    day=datetime.fromisoformat(c['day'])
    payload=dict(start_datetime=(day-timedelta(days=1)).isoformat()+'Z',end_datetime=(day+timedelta(days=1)).isoformat()+'Z',event_type='leave')
    r=call(c,'POST',path,json=payload);assert r.status_code==200,r.text
    assert slots(c)==[]
    r=call(c,'DELETE',path+'/'+r.json()['block_id']);assert r.status_code==200
    assert len(slots(c))==16


def test_doctor_block_cancellation_cannot_target_unaffected_appointment(clinic):
    c=clinic; old=appointment(c,'12:00');c['db'].appointments.insert_one(old.copy())
    r=call(c,'POST','/clinic/doctors-x/me/blocked-slots/cancel-appointment',role='doctor',json=block(c,appointment_id=old['appointment_id']))
    assert r.status_code==409,r.text
    assert c['db'].appointments.find_one({'appointment_id':old['appointment_id']})['status']=='Confirmed'
