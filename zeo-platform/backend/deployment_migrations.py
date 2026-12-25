"""Idempotent, no-log deployment migrations. Back up Mongo before execution."""
from db import db
from field_encryption import encrypt_field, decrypt_field, ciphertext_version, active_version
from models import utcnow

async def encrypt_consultation_urls(meeting_filter=None):
    migrated=0; active=active_version()
    async for row in db.consultation_meetings.find(meeting_filter or {}, {"_id":0,"meeting_id":1,"join_url":1,"host_url":1}):
        updates={}
        for field in ("join_url","host_url"):
            value=row.get(field)
            version=ciphertext_version(value)
            if value and version != active:
                plaintext=value if version is None else decrypt_field(value)
                updates[field]=encrypt_field(plaintext,active)
        if updates:
            updates["encryption_migrated_at"]=utcnow()
            cas={"meeting_id":row["meeting_id"],"join_url":row.get("join_url"),"host_url":row.get("host_url")}
            result=await db.consultation_meetings.update_one(cas,{"$set":updates})
            migrated+=result.modified_count
    return {"migrated":migrated}

async def consultation_encryption_integrity(meeting_filter=None):
    counts={"rows":0,"plaintext":0,"tampered_or_unknown":0,"stale_version":0};active=active_version()
    async for row in db.consultation_meetings.find(meeting_filter or {}, {"_id":0,"join_url":1,"host_url":1}):
        counts["rows"]+=1
        for field in ("join_url","host_url"):
            value=row.get(field)
            if not value: continue
            version=ciphertext_version(value)
            if not version: counts["plaintext"]+=1;continue
            if version!=active: counts["stale_version"]+=1
            try: decrypt_field(value)
            except (ValueError,RuntimeError): counts["tampered_or_unknown"]+=1
    counts["ok"]=not any(counts[k] for k in ("plaintext","tampered_or_unknown","stale_version"))
    return counts
