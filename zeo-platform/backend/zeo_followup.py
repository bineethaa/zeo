"""Author-scoped private drafts and explicitly shared follow-up summaries."""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from zeo_access import allows


class PrivateNoteInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=20000)


class SharedSummaryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str = Field(min_length=1, max_length=8000)
    next_steps: str = Field(min_length=1, max_length=8000)
    audience_user_ids: list[str] = Field(min_length=1, max_length=50)


def register_followup_routes(router, db, identity, child_access):
    @router.post('/children/{child_id}/summaries/{summary_id}/review')
    async def acknowledge_summary(child_id: str, summary_id: str,
                                  user=Depends(identity)):
        child, _ = await child_access(child_id, user, 'read_summary')
        summary = await db.zeo_shared_summaries.find_one(dict(
            summary_id=summary_id, child_id=child_id,
            organization_id=child['organization_id'], status='published',
            audience_user_ids=user['user_id']), {'_id': 0, 'summary_id': 1})
        if not summary:
            raise HTTPException(404, 'Summary not found or unavailable')
        key = dict(summary_id=summary_id, child_id=child_id,
            organization_id=child['organization_id'], user_id=user['user_id'])
        # One receipt per recipient; retries retain the original server timestamp.
        try:
            await db.zeo_summary_reviews.update_one(key, {'$setOnInsert': {
                **key, 'reviewed_at': datetime.now(timezone.utc)}}, upsert=True)
        except Exception as error:
            if getattr(error, 'code', None) != 11000:
                raise
            # A simultaneous retry may have inserted the unique receipt first.
        receipt = await db.zeo_summary_reviews.find_one(key,
            {'_id': 0, 'summary_id': 1, 'reviewed_at': 1})
        if not receipt:
            raise HTTPException(409, 'Review could not be recorded; retry')
        return receipt

    @router.get('/children/{child_id}/summary-reviews')
    async def own_reviews(child_id: str, user=Depends(identity)):
        child, _ = await child_access(child_id, user, 'read_summary')
        # Only return receipts for summaries still visible to this recipient.
        visible = await db.zeo_shared_summaries.find(dict(child_id=child_id,
            organization_id=child['organization_id'], status='published',
            audience_user_ids=user['user_id']),
            {'_id': 0, 'summary_id': 1}).sort('published_at', -1).limit(100).to_list(100)
        return await db.zeo_summary_reviews.find(dict(child_id=child_id,
            organization_id=child['organization_id'], user_id=user['user_id'],
            summary_id={'$in': [s['summary_id'] for s in visible if s.get('summary_id')]}),
            {'_id': 0, 'summary_id': 1, 'reviewed_at': 1}).limit(100).to_list(100)

    async def professional_access(child_id, user, action):
        child, member = await child_access(child_id, user, 'write_summary')
        if action == 'private_note' and not allows(
            member, user_id=user['user_id'], child_id=child_id,
            organization_id=child['organization_id'], action=action,
            author_user_id=user['user_id'],
        ):
            raise HTTPException(404, 'Record not found or unavailable')
        return child

    @router.post('/children/{child_id}/private-notes', status_code=201)
    async def save_private(child_id: str, payload: PrivateNoteInput,
                           user=Depends(identity)):
        child = await professional_access(child_id, user, 'private_note')
        if not payload.text.strip():
            raise HTTPException(422, 'Write a note before saving')
        record = dict(note_id=str(uuid4()), child_id=child_id,
            organization_id=child['organization_id'], author_user_id=user['user_id'],
            text=payload.text.strip(), created_at=datetime.now(timezone.utc))
        await db.zeo_private_notes.insert_one(record)
        return {'note_id': record['note_id'], 'status': 'private'}

    @router.get('/children/{child_id}/private-notes')
    async def own_private_notes(child_id: str, user=Depends(identity)):
        child = await professional_access(child_id, user, 'private_note')
        return await db.zeo_private_notes.find(dict(child_id=child_id,
            organization_id=child['organization_id'], author_user_id=user['user_id']),
            {'_id': 0, 'note_id': 1, 'text': 1, 'created_at': 1}).sort(
                'created_at', -1).limit(100).to_list(100)

    @router.post('/children/{child_id}/summaries', status_code=201)
    async def publish_summary(child_id: str, payload: SharedSummaryInput,
                              user=Depends(identity)):
        child = await professional_access(child_id, user, 'write_summary')
        if not payload.summary.strip() or not payload.next_steps.strip():
            raise HTTPException(422, 'Summary and next steps are required')
        audience = list(dict.fromkeys(payload.audience_user_ids))
        # Validate every recipient against current child and organisation access.
        # The read route rechecks the requesting member on every subsequent read.
        for recipient in audience:
            member = await db.zeo_memberships.find_one(dict(user_id=recipient,
                child_id=child_id, organization_id=child['organization_id'],
                status='active'), {'_id': 0})
            if not allows(member, user_id=recipient, child_id=child_id,
                organization_id=child['organization_id'], action='read_summary'):
                raise HTTPException(422, 'Choose an audience with current summary access')
        record = dict(summary_id=str(uuid4()), child_id=child_id,
            organization_id=child['organization_id'], author_user_id=user['user_id'],
            author_name=user.get('name', 'Practitioner'), status='published',
            summary=payload.summary.strip(), next_steps=payload.next_steps.strip(),
            audience_user_ids=audience, published_at=datetime.now(timezone.utc))
        await db.zeo_shared_summaries.insert_one(record)
        return {'summary_id': record['summary_id'], 'status': 'published',
                'audience_user_ids': audience}
