"""Zeo support-network workflows, sharing MediGenie identity and database."""
from datetime import datetime, timezone
from uuid import uuid4
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from zeo_access import allows

class StrictInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
class Booking(StrictInput):
    slot_id: str
class Observation(StrictInput):
    text: str = Field(min_length=1, max_length=4000)
class ThreadInput(StrictInput):
    title: str = Field(min_length=1,max_length=100)
    kind: Literal['direct','child','organization']
    member_ids: list[str] = Field(min_length=1,max_length=50)
    child_id: str | None = None
class MessageInput(Observation):
    client_id: str = Field(min_length=1,max_length=100)

def register_workspace(router, db, identity, child_access):
    async def membership(child_id,user):
        child=await db.zeo_children.find_one({'child_id':child_id,'status':'active'},{'_id':0})
        if not child: raise HTTPException(404,'Child unavailable')
        m=await db.zeo_memberships.find_one({'child_id':child_id,'organization_id':child['organization_id'],'user_id':user['user_id'],'status':'active'},{'_id':0})
        if not m or not any(allows(m,user_id=user['user_id'],child_id=child_id,organization_id=child['organization_id'],action=a) for a in ['read_summary','book','post_observation','child_view']):
            raise HTTPException(404,'Child unavailable')
        return child,m
    @router.get('/workspace')
    async def workspace(user=Depends(identity)):
        memberships=await db.zeo_memberships.find({'user_id':user['user_id'],'status':'active'},{'_id':0}).limit(100).to_list(100)
        children=[]
        for m in memberships:
            try: child,member=await membership(m['child_id'],user)
            except HTTPException: continue
            actions=[a for a in ['book','read_summary','write_summary','private_note','manage_circle','post_observation','child_view'] if allows(member,user_id=user['user_id'],child_id=child['child_id'],organization_id=child['organization_id'],action=a,author_user_id=user['user_id'])]
            children.append({'child_id':child['child_id'],'name':child['name'],'preferences':child.get('preferences',''),'actions':actions})
        pending=await db.zeo_memberships.find({'user_id':user['user_id'],'status':'pending'},{'_id':0,'membership_id':1,'child_id':1,'display_name':1,'role':1}).limit(50).to_list(50)
        return {'children':children,'invitations':pending,'role':user['role'],'organization_id':user.get('organization_id')}
    @router.get('/people')
    async def people(user=Depends(identity)):
        org=user.get('organization_id')
        if not org:return []
        return await db.users.find({'organization_id':org,'status':'active','role':{'$ne':'child'}},{'_id':0,'user_id':1,'name':1,'role':1}).limit(100).to_list(100)
    @router.get('/children/{child_id}/appointments')
    async def appointments(child_id,user=Depends(identity)):
        child,_=await membership(child_id,user)
        return await db.zeo_appointments.find({'child_id':child_id,'organization_id':child['organization_id']},{'_id':0}).sort('starts_at',1).limit(100).to_list(100)
    @router.get('/children/{child_id}/slots')
    async def slots(child_id,user=Depends(identity)):
        child,_=await child_access(child_id,user,'book')
        return await db.zeo_slots.find({'organization_id':child['organization_id'],'booking_id':None,'starts_at':{'$gt':datetime.now(timezone.utc)}},{'_id':0}).sort('starts_at',1).limit(100).to_list(100)
    @router.post('/children/{child_id}/appointments',status_code=201)
    async def book(child_id,payload:Booking,user=Depends(identity)):
        child,_=await child_access(child_id,user,'book')
        booking_id=str(uuid4())
        # A unique slot document is the atomic reservation authority.
        slot=await db.zeo_slots.find_one_and_update({'slot_id':payload.slot_id,'organization_id':child['organization_id'],'booking_id':None,'starts_at':{'$gt':datetime.now(timezone.utc)}},{'$set':{'booking_id':booking_id}})
        if not slot:raise HTTPException(409,'This time is no longer available. Choose another slot.')
        record={k:slot[k] for k in ['slot_id','organization_id','practitioner_id','practitioner_name','service','starts_at']}
        record.update(appointment_id=booking_id,child_id=child_id,booked_by=user['user_id'],status='confirmed',created_at=datetime.now(timezone.utc))
        try: await db.zeo_appointments.insert_one(record)
        except Exception:
            await db.zeo_slots.update_one({'slot_id':slot['slot_id'],'booking_id':booking_id},{'$set':{'booking_id':None}})
            raise
        record.pop('_id',None)
        return record
    @router.post('/children/{child_id}/appointments/{appointment_id}/cancel')
    async def cancel(child_id,appointment_id,user=Depends(identity)):
        child,_=await child_access(child_id,user,'book')
        result=await db.zeo_appointments.find_one_and_update({'appointment_id':appointment_id,'child_id':child_id,'organization_id':child['organization_id'],'status':'confirmed'},{'$set':{'status':'cancelled','cancelled_by':user['user_id']}})
        if not result:raise HTTPException(409,'Appointment is unavailable or already cancelled')
        await db.zeo_slots.update_one({'slot_id':result['slot_id'],'booking_id':appointment_id},{'$set':{'booking_id':None}})
        return {'status':'cancelled'}
    @router.get('/children/{child_id}/observations')
    async def observations(child_id,user=Depends(identity)):
        child,_=await child_access(child_id,user,'post_observation')
        return await db.zeo_observations.find({'child_id':child_id,'organization_id':child['organization_id']},{'_id':0}).sort('created_at',-1).limit(100).to_list(100)
    @router.post('/children/{child_id}/observations',status_code=201)
    async def observe(child_id,payload:Observation,user=Depends(identity)):
        child,_=await child_access(child_id,user,'post_observation')
        if not payload.text.strip():raise HTTPException(422,'Write an observation')
        record={'observation_id':str(uuid4()),'child_id':child_id,'organization_id':child['organization_id'],'text':payload.text.strip(),'author_name':user['name'],'author_user_id':user['user_id'],'created_at':datetime.now(timezone.utc)}
        await db.zeo_observations.insert_one(record)
        return {'observation_id':record['observation_id']}
    async def thread_access(thread_id,user):
        thread=await db.zeo_threads.find_one({'thread_id':thread_id,'member_ids':user['user_id'],'status':'active'},{'_id':0})
        if not thread or thread['organization_id']!=user.get('organization_id'):raise HTTPException(404,'Conversation unavailable')
        if thread.get('child_id'):await child_access(thread['child_id'],user,'post_observation')
        return thread
    @router.get('/threads')
    async def threads(user=Depends(identity)):
        rows=await db.zeo_threads.find({'organization_id':user.get('organization_id'),'member_ids':user['user_id'],'status':'active'},{'_id':0}).limit(100).to_list(100)
        result=[]
        for t in rows:
            try:await thread_access(t['thread_id'],user)
            except HTTPException:continue
            result.append(t)
        return result
    @router.post('/threads',status_code=201)
    async def create_thread(payload:ThreadInput,user=Depends(identity)):
        org=user.get('organization_id')
        if not org or user['role']=='child':raise HTTPException(403,'Conversation creation unavailable')
        members=list(dict.fromkeys([user['user_id'],*payload.member_ids]))
        if payload.kind=='direct' and len(members)!=2:raise HTTPException(422,'Choose one recipient')
        if payload.kind=='organization' and (payload.child_id or user['role'] not in ['clinic_admin','school_admin','super_admin']):raise HTTPException(403,'An organisation administrator must create this group')
        if payload.kind=='child':
            if not payload.child_id:raise HTTPException(422,'Choose a child')
            await child_access(payload.child_id,user,'manage_circle')
        if payload.kind=='direct' and not payload.child_id and user['role'] in ['parent','caregiver']:
            raise HTTPException(422,'Choose the child whose circle this conversation belongs to')
        for uid in members:
            recipient=await db.users.find_one({'user_id':uid,'organization_id':org,'status':'active','role':{'$ne':'child'}},{'_id':0})
            if not recipient:raise HTTPException(422,'Choose active people in your organisation')
            if payload.child_id:await child_access(payload.child_id,recipient,'post_observation')
            elif recipient['role'] in ['parent','caregiver']:raise HTTPException(422,'Family conversations need a child context')
        record={'thread_id':str(uuid4()),'organization_id':org,'title':payload.title.strip(),'kind':payload.kind,'child_id':payload.child_id,'member_ids':members,'created_by':user['user_id'],'status':'active'}
        if not record['title']:raise HTTPException(422,'Enter a conversation name')
        await db.zeo_threads.insert_one(record);record.pop('_id',None);return record
    @router.get('/threads/{thread_id}/messages')
    async def messages(thread_id,user=Depends(identity)):
        await thread_access(thread_id,user)
        rows=await db.zeo_messages.find({'thread_id':thread_id},{'_id':0}).sort('created_at',-1).limit(100).to_list(100)
        return list(reversed(rows))
    @router.post('/threads/{thread_id}/messages',status_code=201)
    async def message(thread_id,payload:MessageInput,user=Depends(identity)):
        await thread_access(thread_id,user)
        if not payload.text.strip():raise HTTPException(422,'Write a message')
        key={'thread_id':thread_id,'author_user_id':user['user_id'],'client_id':payload.client_id}
        record={**key,'message_id':str(uuid4()),'text':payload.text.strip(),'author_name':user['name'],'created_at':datetime.now(timezone.utc)}
        await db.zeo_messages.update_one(key,{'$setOnInsert':record},upsert=True)
        return await db.zeo_messages.find_one(key,{'_id':0})
