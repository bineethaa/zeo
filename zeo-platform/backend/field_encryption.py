"""Versioned authenticated field encryption with rotation/KMS adapter boundary."""
import os
from cryptography.fernet import Fernet, InvalidToken

PREFIX="mgenc"
def _keys():
    values={}
    raw=os.environ.get("FIELD_ENCRYPTION_KEYS","")
    for item in raw.split(","):
        if ":" in item:
            version,key=item.split(":",1); values[version.strip()]=Fernet(key.strip().encode())
    if not values and os.environ.get("APP_ENV","development").lower() in {"production","prod"}:
        raise RuntimeError("FIELD_ENCRYPTION_KEYS is required in production")
    return values

def encrypt_field(value,version=None):
    if value is None:return None
    keys=_keys()
    if not keys: raise RuntimeError("Field encryption key is unavailable")
    version=version or os.environ.get("FIELD_ENCRYPTION_ACTIVE_VERSION") or sorted(keys)[-1]
    if version not in keys: raise RuntimeError("Active field encryption key version is unavailable")
    token=keys[version].encrypt(str(value).encode()).decode()
    return f"{PREFIX}:{version}:{token}"

def decrypt_field(value):
    if value is None:return None
    parts=str(value).split(":",2)
    if len(parts)!=3 or parts[0]!=PREFIX: raise ValueError("Plaintext or unsupported ciphertext rejected")
    key=_keys().get(parts[1])
    if not key: raise RuntimeError("Ciphertext key version is unavailable")
    try:return key.decrypt(parts[2].encode()).decode()
    except InvalidToken as exc: raise ValueError("Ciphertext authentication failed") from exc

def ciphertext_version(value):
    parts=str(value or "").split(":",2);return parts[1] if len(parts)==3 and parts[0]==PREFIX else None

def active_version():
    keys=_keys(); version=os.environ.get("FIELD_ENCRYPTION_ACTIVE_VERSION") or (sorted(keys)[-1] if keys else None)
    if not version or version not in keys: raise RuntimeError("Active field encryption key version is unavailable")
    return version
