"""Bind child-scoped API to production database and verified identity."""
from auth import get_current_user
from db import db
from zeo_api import create_zeo_router

router = create_zeo_router(db, get_current_user)

async def ensure_zeo_indexes():
    await db.zeo_children.create_index('child_id', unique=True)
    await db.zeo_memberships.create_index('membership_id', unique=True)
    await db.zeo_memberships.create_index([('organization_id', 1), ('child_id', 1), ('user_id', 1)], unique=True)
    await db.zeo_shared_summaries.create_index([('organization_id', 1), ('child_id', 1), ('published_at', -1)])
    await db.zeo_shared_summaries.create_index('summary_id', unique=True,
        partialFilterExpression={'summary_id': {'$type': 'string'}})
    await db.zeo_private_notes.create_index('note_id', unique=True)
    await db.zeo_private_notes.create_index([('organization_id', 1), ('child_id', 1), ('author_user_id', 1), ('created_at', -1)])
    await db.zeo_summary_reviews.create_index([('organization_id', 1), ('child_id', 1), ('summary_id', 1), ('user_id', 1)], unique=True)

    await db.zeo_slots.create_index('slot_id', unique=True)
    await db.zeo_appointments.create_index('appointment_id', unique=True)
    await db.zeo_threads.create_index('thread_id', unique=True)
    await db.zeo_messages.create_index([('thread_id',1),('author_user_id',1),('client_id',1)], unique=True)
