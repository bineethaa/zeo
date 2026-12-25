"""Authentication: Emergent Google Auth + JWT email/password hybrid."""
import os
import secrets
import string
from datetime import datetime, timedelta, timezone
from typing import Optional
import bcrypt
import jwt
import requests
from fastapi import HTTPException, Request, Depends
from db import db
from models import gen_id, utcnow
from staff_sessions import enforce_staff_session

# FIX (SEC-001): JWT_SECRET MUST be set in production. We fail-fast at import
# if it is missing or still set to the known dev fallback value. This prevents
# token-forgery attacks that exploit a predictable secret.
_DEV_FALLBACKS = {"medigenie-dev-secret-change-me", "change-me", "secret", ""}
JWT_SECRET = os.environ.get("JWT_SECRET", "").strip()
if not JWT_SECRET or JWT_SECRET in _DEV_FALLBACKS:
    raise RuntimeError(
        "JWT_SECRET environment variable is required and must NOT match the "
        "documented dev fallback. Generate one with: openssl rand -hex 64 ."
    )
JWT_ALG = "HS256"
JWT_EXP_DAYS = 7
JWT_ISSUER = "medigenie"


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


def generate_temp_password(length: int = 14) -> str:
    """FIX (SEC-004): generate a random per-user temporary password instead of
    using a hard-coded `password123` that is identical across all auto-provisioned
    accounts. Callers must surface the generated value to the operator so it
    can be communicated to the new user out-of-band.
    """
    alphabet = string.ascii_letters + string.digits
    # Avoid characters that look alike (0/O, 1/l/I) to keep transcription clean
    alphabet = alphabet.translate({ord(c): None for c in "0O1lI"})
    return "".join(secrets.choice(alphabet) for _ in range(length))


def make_jwt(user_id: str, token_version: int = 0) -> str:
    payload = {
        "sub": user_id,
        "ver": token_version,
        "jti": secrets.token_urlsafe(24),
        "iss": JWT_ISSUER,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(days=JWT_EXP_DAYS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def decode_jwt(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(
            token, JWT_SECRET, algorithms=[JWT_ALG],
            issuer=JWT_ISSUER, options={"require": ["exp", "iat", "sub"]},
        )
        return payload.get("sub")
    except Exception:
        return None


def decode_jwt_claims(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG], issuer=JWT_ISSUER,
                          options={"require": ["exp", "iat", "sub"]})
    except Exception:
        return None


async def resolve_session_token(token: str) -> Optional[str]:
    """Resolve an emergent session_token to user_id by DB lookup."""
    sess = await db.user_sessions.find_one(
        {"session_token": token}, {"_id": 0}
    )
    if not sess:
        return None
    expires_at = sess.get("expires_at")
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except Exception:
            return None
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at and expires_at < datetime.now(timezone.utc):
        return None
    return sess["user_id"]


EMERGENT_AUTH_URL = "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data"


async def get_current_user(request: Request):
    """Authenticator: tries cookie session_token first, then Authorization: Bearer JWT."""
    # 1. Cookie session_token (Emergent Google)
    token = request.cookies.get("session_token")
    user_id = None
    auth_h = request.headers.get("Authorization", "")
    claims = None
    credential = token
    if token:
        user_id = await resolve_session_token(token)
    # 2. Authorization header (JWT)
    if not user_id:
        if auth_h.startswith("Bearer "):
            jwt_tok = auth_h[7:]
            credential = jwt_tok
            claims = decode_jwt_claims(jwt_tok)
            user_id = claims.get("sub") if claims else None
            # Also try as a session_token (Google Auth via header)
            if not user_id:
                user_id = await resolve_session_token(jwt_tok)
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if user.get("status","active") != "active":
        raise HTTPException(status_code=401, detail="Account is not active")
    if user.get("must_change_password") and request.url.path not in {"/api/auth/me","/api/auth/logout","/api/profile","/api/profile/change-password"}:
        raise HTTPException(status_code=428, detail="Password change required")
    if auth_h.startswith("Bearer ") and claims and int(claims.get("ver", 0)) != int(user.get("token_version", 0)):
        raise HTTPException(status_code=401, detail="Session expired")

    await enforce_staff_session(
        credential, user,
        activity=request.method == "POST" and request.url.path == "/api/auth/activity",
    )

    memberships = await db.user_clinic_memberships.find(
        {"user_id": user_id, "status": "active"}, {"_id": 0}
    ).to_list(100)
    user["clinic_memberships"] = memberships
    if memberships and user.get("clinic_id") not in {m.get("clinic_id") for m in memberships}:
        active_context=next((m for m in memberships if m.get("is_primary")),memberships[0])
        user["clinic_id"]=active_context["clinic_id"]
        user["role"]=active_context.get("legacy_role_slug") or user.get("role")
    if not user.get("clinic_id") and memberships:
        primary = next((m for m in memberships if m.get("is_primary")), memberships[0])
        user["clinic_id"] = primary["clinic_id"]
        user["role"] = primary.get("legacy_role_slug") or user.get("role")

    # Branch selection is request-scoped and never trusts the client without
    # an active membership. Legacy users keep their original clinic context.
    requested_branch = request.headers.get("X-Branch-ID")
    if requested_branch and user.get("role") != "super_admin":
        selected = next((m for m in memberships
                         if (m.get("branch_id") or m.get("clinic_id")) == requested_branch), None)
        branch = await db.clinics.find_one(
            {"clinic_id": requested_branch, "status": "active", "deleted_at": None}, {"_id": 0}
        )
        if not selected or not branch:
            raise HTTPException(status_code=403, detail="Branch context is not assigned or active")
        current_org = branch.get("organization_id")
        primary_branch = await db.clinics.find_one({"clinic_id": user.get("clinic_id")}, {"_id": 0})
        if primary_branch and primary_branch.get("organization_id") != current_org:
            raise HTTPException(status_code=403, detail="Cross-organization branch context denied")
        user["clinic_id"] = requested_branch
        user["organization_id"] = current_org
        user["role"] = selected.get("legacy_role_slug") or user.get("role")
    elif user.get("clinic_id"):
        branch = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
        if branch:
            user["organization_id"] = branch.get("organization_id")

    # Impersonation: if active session has impersonated_user_id, swap
    imp = await db.impersonation_sessions.find_one(
        {"super_admin_id": user_id, "status": "active"}, {"_id": 0}
    )
    if imp:
        expires_at = imp.get("expires_at")
        if isinstance(expires_at, str):
            try:
                expires_at = datetime.fromisoformat(expires_at)
            except ValueError:
                expires_at = None
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if not expires_at or expires_at <= datetime.now(timezone.utc):
            await db.impersonation_sessions.update_one(
                {"impersonation_id": imp["impersonation_id"], "status": "active"},
                {"$set": {"status": "expired", "ended_at": utcnow()}},
            )
            return user
        target = await db.users.find_one(
            {"user_id": imp["impersonated_user_id"]}, {"_id": 0, "password_hash": 0}
        )
        if target and target.get("status", "active") == "active" and not target.get("deleted_at"):
            target["_impersonated_by"] = user_id
            target["_impersonation_id"] = imp["impersonation_id"]
            target["_impersonation_expires_at"] = imp.get("expires_at")
            return target
        await db.impersonation_sessions.update_one(
            {"impersonation_id": imp["impersonation_id"], "status": "active"},
            {"$set": {"status": "ended", "ended_at": utcnow(), "end_reason": "target_unavailable"}},
        )

    return user


def require_role(*roles: str):
    async def checker(user: dict = Depends(get_current_user)):
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail=f"Requires one of: {roles}")
        return user

    return checker


def require_same_clinic(user: dict, clinic_id: Optional[str]):
    """Enforce tenant isolation. Super admin bypasses unless impersonating."""
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        return True
    if user.get("clinic_id") and user["clinic_id"] == clinic_id:
        return True
    raise HTTPException(status_code=403, detail="Cross-tenant access denied")


async def emergent_fetch_session(session_id: str) -> dict:
    """Fetch session data from Emergent Google Auth."""
    try:
        r = requests.get(
            EMERGENT_AUTH_URL,
            headers={"X-Session-ID": session_id},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Emergent auth failed: {e}")


async def log_audit(
    *,
    actor_user_id: str,
    action: str,
    clinic_id: Optional[str] = None,
    target_user_id: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    description: Optional[str] = None,
    metadata: Optional[dict] = None,
):
    doc = {
        "log_id": gen_id("log"),
        "clinic_id": clinic_id,
        "actor_user_id": actor_user_id,
        "target_user_id": target_user_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "description": description,
        "metadata": metadata or {},
        "created_at": utcnow(),
    }
    await db.audit_logs.insert_one(doc)
