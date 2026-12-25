"""Injectable Zeo API factory for isolated HTTP and database testing."""
from fastapi import APIRouter, Depends, HTTPException
from zeo_access import allows
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zeo_followup import register_followup_routes
from zeo_workspace import register_workspace

class InvitationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_user_id: str = Field(min_length=1, max_length=120)
    role: Literal["teacher", "caregiver", "therapist", "special_educator"]
    scope: Literal["summaries", "discussion", "scheduling"]


def create_zeo_router(db, get_current_user):
    router = APIRouter(prefix='/api/zeo', tags=['zeo'])
    async def child_access(child_id, user, action):
        child = await db.zeo_children.find_one({'child_id': child_id, 'status': 'active'}, {'_id': 0})
        if not child:
            raise HTTPException(404, 'Child not found or unavailable')
        membership = await db.zeo_memberships.find_one({
            'user_id': user['user_id'], 'child_id': child_id,
            'organization_id': child['organization_id'], 'status': 'active',
        }, {'_id': 0})
        if not allows(membership, user_id=user['user_id'], child_id=child_id,
                      organization_id=child['organization_id'], action=action):
            # Do not disclose existence to a caller without membership.
            raise HTTPException(404, 'Child not found or unavailable')
        return child, membership

    @router.get('/children/{child_id}/summaries')
    async def summaries(child_id: str, user=Depends(get_current_user)):
        child, membership = await child_access(child_id, user, 'read_summary')
        query = {'child_id': child_id, 'organization_id': child['organization_id'],
                 'status': 'published', 'audience_user_ids': user['user_id']}
        # Explicit projection prevents private clinical fields leaking through a mixed record.
        return await db.zeo_shared_summaries.find(query, {
            '_id': 0, 'summary_id': 1, 'child_id': 1, 'author_name': 1,
            'summary': 1, 'next_steps': 1, 'published_at': 1,
        }).sort('published_at', -1).limit(100).to_list(100)

    @router.get('/children/{child_id}/circle')
    async def circle(child_id: str, user=Depends(get_current_user)):
        child, membership = await child_access(child_id, user, 'manage_circle')
        return await db.zeo_memberships.find({
            'child_id': child_id, 'organization_id': child['organization_id'],
            'status': {'$in': ['active', 'pending']},
        }, {'_id': 0, 'membership_id': 1, 'display_name': 1, 'role': 1,
            'scope': 1, 'status': 1}).limit(100).to_list(100)
    @router.post('/children/{child_id}/invitations', status_code=201)
    async def invite(child_id: str, payload: InvitationInput, user=Depends(get_current_user)):
        child, _ = await child_access(child_id, user, 'manage_circle')
        recipient = await db.users.find_one({'user_id': payload.recipient_user_id, 'status': 'active'}, {'_id': 0, 'user_id': 1, 'name': 1})
        if not recipient or recipient['user_id'] == user['user_id']:
            raise HTTPException(400, 'Choose an eligible recipient account')
        # Unique child/user/organisation index serializes duplicate invitation creation.
        record = dict(membership_id=str(uuid4()), user_id=recipient['user_id'],
                      child_id=child_id, organization_id=child['organization_id'],
                      role=payload.role, scope=payload.scope, status='pending',
                      display_name=recipient.get('name', 'Circle member'),
                      invited_by=user['user_id'], created_at=datetime.now(timezone.utc),
                      expires_at=datetime.now(timezone.utc) + timedelta(days=7))
        try:
            await db.zeo_memberships.insert_one(record)
        except Exception as error:
            if getattr(error, 'code', None) == 11000:
                raise HTTPException(409, 'A membership already exists for this child and recipient') from error
            raise
        return {'membership_id': record['membership_id'], 'status': 'pending'}

    @router.post('/children/{child_id}/invitations/{membership_id}/accept')
    async def accept(child_id: str, membership_id: str, user=Depends(get_current_user)):
        # Activation changes the existing record atomically; no second membership write.
        child = await db.zeo_children.find_one({'child_id': child_id, 'status': 'active'}, {'_id': 0})
        if not child:
            raise HTTPException(404, 'Invitation not available')
        pending = await db.zeo_memberships.find_one({'membership_id': membership_id,
            'child_id': child_id, 'organization_id': child['organization_id'],
            'user_id': user['user_id'], 'status': 'pending'}, {'_id': 0})
        if not pending:
            raise HTTPException(404, 'Invitation not available')
        # Parent must still have authority at acceptance time.
        try:
            await child_access(child_id, {'user_id': pending['invited_by']}, 'manage_circle')
        except HTTPException:
            raise HTTPException(404, 'Invitation not available')
        now = datetime.now(timezone.utc)
        result = await db.zeo_memberships.update_one({'membership_id': membership_id,
            'user_id': user['user_id'], 'status': 'pending', 'expires_at': {'$gt': now}},
            {'$set': {'status': 'active', 'accepted_at': now}, '$unset': {'expires_at': ''}})
        if result.modified_count != 1:
            raise HTTPException(409, 'Invitation expired or no longer available')
        return {'membership_id': membership_id, 'status': 'active'}

    @router.post('/children/{child_id}/circle/{membership_id}/revoke')
    async def revoke(child_id: str, membership_id: str, user=Depends(get_current_user)):
        child, _ = await child_access(child_id, user, 'manage_circle')
        result = await db.zeo_memberships.update_one({'membership_id': membership_id,
            'child_id': child_id, 'organization_id': child['organization_id'],
            'role': {'$ne': 'parent'}, 'status': {'$in': ['active', 'pending']}},
            {'$set': {'status': 'revoked', 'revoked_by': user['user_id'],
                      'revoked_at': datetime.now(timezone.utc)}})
        if result.modified_count != 1:
            raise HTTPException(404, 'Membership not available')
        return {'membership_id': membership_id, 'status': 'revoked'}

    register_followup_routes(router, db, get_current_user, child_access)
    register_workspace(router, db, get_current_user, child_access)
    return router
