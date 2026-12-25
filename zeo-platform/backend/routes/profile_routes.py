"""Universal self-service profile and security."""
import hashlib, hmac, re, secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from db import db
from models import utcnow, gen_id
from auth import get_current_user, hash_password, verify_password, log_audit
from auth import JWT_SECRET
from field_encryption import encrypt_field
from pymongo.errors import DuplicateKeyError

router = APIRouter(prefix="/api/profile", tags=["profile"])
async def ensure_profile_indexes():
    await db.users.create_index("email",unique=True)
    await db.email_change_claims.create_index("normalized_email",unique=True)
    await db.email_change_otps.create_index("expires_at",expireAfterSeconds=86400)

class PersonalProfile(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    picture: str | None = Field(default=None, max_length=1000)
class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=128)
    @field_validator("new_password")
    @classmethod
    def complex_password(cls, value):
        if not all(re.search(pattern,value) for pattern in (r"[a-z]",r"[A-Z]",r"\d",r"[^A-Za-z0-9]")):
            raise ValueError("Password must include upper, lower, number and symbol")
        return value
class EmailRequest(BaseModel):
    new_email: EmailStr
    current_password: str
class EmailConfirm(BaseModel):
    new_email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")

def _otp_hash(uid, email, code):
    return hmac.new(JWT_SECRET.encode(),f"{uid}:{email}:{code}".encode(),hashlib.sha256).hexdigest()

def _as_utc_datetime(value):
    """Normalize legacy ISO timestamps and current BSON datetimes for comparisons."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value

@router.get("")
async def get_profile(user=Depends(get_current_user)):
    return {k: user.get(k) for k in ("user_id","name","email","phone","picture","role","clinic_id","status")}

@router.patch("")
async def update_profile(payload: PersonalProfile, user=Depends(get_current_user)):
    data=payload.model_dump(); data["updated_at"]=utcnow()
    await db.users.update_one({"user_id":user["user_id"]},{"$set":data})
    if user.get("role") == "patient":
        # Only records belonging to this authenticated identity are synchronized.
        # No matching by editable phone/email and no changes to medical fields.
        await db.patients.update_many(
            {"user_id": user["user_id"]},
            {"$set": {key: data[key] for key in ("name", "phone", "updated_at")}},
        )
    await log_audit(actor_user_id=user["user_id"],action="profile_update",clinic_id=user.get("clinic_id"),entity_type="user",entity_id=user["user_id"],description="Personal profile updated")
    return {"ok":True}

@router.post("/change-password")
async def change_password(payload: PasswordChange, user=Depends(get_current_user)):
    now=datetime.now(timezone.utc); window={"$gte":now-timedelta(minutes=15)}
    if await db.account_security_attempts.count_documents({"user_id":user["user_id"],"type":"password_change","created_at":window})>=5:
        raise HTTPException(429,"Too many password attempts")
    stored=await db.users.find_one({"user_id":user["user_id"]})
    if not stored or not verify_password(payload.current_password,stored.get("password_hash","")):
        await db.account_security_attempts.insert_one({"user_id":user["user_id"],"type":"password_change","created_at":now})
        await log_audit(actor_user_id=user["user_id"],action="password_change_failed",clinic_id=user.get("clinic_id"),entity_type="user",entity_id=user["user_id"],description="Password change rejected")
        raise HTTPException(400,"Current password is incorrect")
    if verify_password(payload.new_password,stored.get("password_hash","")):
        raise HTTPException(422,"New password must be different")
    await db.users.update_one({"user_id":user["user_id"]},{"$set":{"password_hash":hash_password(payload.new_password),"must_change_password":False,"password_changed_at":utcnow(),"token_version":int(stored.get("token_version",0))+1}})
    await db.user_sessions.delete_many({"user_id":user["user_id"]})
    await db.account_security_attempts.delete_many({"user_id":user["user_id"],"type":"password_change"})
    await log_audit(actor_user_id=user["user_id"],action="password_change",clinic_id=user.get("clinic_id"),entity_type="user",entity_id=user["user_id"],description="Password changed; sessions revoked")
    return {"ok":True,"reauthenticate":True}

@router.post("/email/request")
async def request_email(payload: EmailRequest,user=Depends(get_current_user)):
    stored=await db.users.find_one({"user_id":user["user_id"]}); email=str(payload.new_email).lower(); now=datetime.now(timezone.utc)
    if not stored or not verify_password(payload.current_password,stored.get("password_hash","")):
        raise HTTPException(400,"Current password is incorrect")
    if email==str(stored.get("email") or "").lower(): raise HTTPException(422,"New email must be different")
    if await db.users.find_one({"email":email,"user_id":{"$ne":user["user_id"]}}):
        raise HTTPException(409,"Email is already in use")
    recent=await db.email_change_otps.count_documents({"user_id":user["user_id"],"created_at":{"$gte":now-timedelta(minutes=15)}})
    if recent>=3: raise HTTPException(429,"Too many verification requests")
    code=f"{secrets.randbelow(1000000):06d}"
    await db.email_change_otps.update_many({"user_id":user["user_id"],"used_at":None},{"$set":{"used_at":now,"superseded":True}})
    await db.email_change_otps.insert_one({"otp_id":gen_id("otp"),"user_id":user["user_id"],"new_email":email,"code_hash":_otp_hash(user["user_id"],email,code),"attempts":0,"created_at":now,"expires_at":now+timedelta(minutes=10),"used_at":None})
    await db.outbound_messages.insert_one({"message_id":gen_id("msg"),"type":"email_change_otp","to":email,"encrypted_payload":encrypt_field(code),"status":"queued","created_at":now})
    await log_audit(actor_user_id=user["user_id"],action="email_change_requested",clinic_id=user.get("clinic_id"),entity_type="user",entity_id=user["user_id"],description="Email verification requested")
    return {"ok":True,"message":"Verification sent"}

@router.post("/email/confirm")
async def confirm_email(payload: EmailConfirm,user=Depends(get_current_user)):
    email=str(payload.new_email).lower(); now=datetime.now(timezone.utc)
    otp=await db.email_change_otps.find_one({"user_id":user["user_id"],"new_email":email,"used_at":None},sort=[("created_at",-1)])
    expires_at=_as_utc_datetime(otp.get("expires_at")) if otp else None
    if not otp or not expires_at or expires_at<now or otp.get("attempts",0)>=5:
        raise HTTPException(400,"Verification code is invalid or expired")
    if not secrets.compare_digest(otp["code_hash"],_otp_hash(user["user_id"],email,payload.code)):
        await db.email_change_otps.update_one({"_id":otp["_id"],"used_at":None},{"$inc":{"attempts":1}})
        raise HTTPException(400,"Verification code is invalid or expired")
    if await db.users.find_one({"email":email,"user_id":{"$ne":user["user_id"]}}):
        raise HTTPException(409,"Email is already in use")
    try: await db.email_change_claims.insert_one({"normalized_email":email,"user_id":user["user_id"],"created_at":now})
    except DuplicateKeyError: raise HTTPException(409,"Email is already in use")
    updated=await db.users.update_one({"user_id":user["user_id"],"email":{"$ne":email}},{"$set":{"email":email,"email_verified_at":now},"$inc":{"token_version":1}})
    if not updated.modified_count:
        await db.email_change_claims.delete_one({"normalized_email":email,"user_id":user["user_id"]})
        raise HTTPException(409,"Email could not be changed")
    result=await db.email_change_otps.update_one({"_id":otp["_id"],"used_at":None},{"$set":{"used_at":now}})
    if not result.modified_count: raise HTTPException(409,"Verification code already used")
    await db.email_change_claims.delete_many({"user_id":user["user_id"],"normalized_email":{"$ne":email}})
    await db.doctors.update_many({"user_id":user["user_id"]},{"$set":{"email":email,"updated_at":now}})
    await db.patients.update_many({"user_id":user["user_id"]},{"$set":{"email":email,"updated_at":now}})
    await db.user_sessions.delete_many({"user_id":user["user_id"]})
    await log_audit(actor_user_id=user["user_id"],action="email_change",clinic_id=user.get("clinic_id"),entity_type="user",entity_id=user["user_id"],description="Verified email address changed")
    return {"ok":True,"reauthenticate":True}
