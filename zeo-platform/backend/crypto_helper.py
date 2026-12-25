"""Fernet-based symmetric encryption for integration credentials at rest.

Uses INTEGRATION_ENCRYPTION_KEY env var (Fernet 32-byte url-safe base64 key).
NEVER commit plaintext credentials to logs, audit metadata, or API responses.
Use `mask()` for displaying secrets back to the operator.
"""
import os
import json
from typing import Any
from cryptography.fernet import Fernet, InvalidToken

_KEY = os.environ.get("INTEGRATION_ENCRYPTION_KEY", "").strip()
if not _KEY:
    raise RuntimeError(
        "INTEGRATION_ENCRYPTION_KEY env var is required. Generate with: "
        "python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
    )

try:
    _fernet = Fernet(_KEY.encode())
except Exception as e:
    raise RuntimeError(f"INTEGRATION_ENCRYPTION_KEY is not a valid Fernet key: {e}")


def encrypt(data: dict | str | None) -> str | None:
    """Return Fernet ciphertext (str). None passes through."""
    if data is None:
        return None
    payload = data if isinstance(data, str) else json.dumps(data, sort_keys=True)
    return _fernet.encrypt(payload.encode()).decode()


def decrypt(token: str | None) -> dict | str | None:
    """Decrypt a Fernet token. Returns dict if it was JSON, else raw string."""
    if not token:
        return None
    try:
        raw = _fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def mask(value: Any, keep: int = 4) -> str:
    """Mask a secret showing only the last `keep` characters."""
    if value is None:
        return ""
    s = str(value)
    if len(s) <= keep:
        return "•" * len(s)
    return s[:3] + "•" * (max(len(s) - 3 - keep, 4)) + s[-keep:]


def mask_credentials(creds: dict | None, secret_fields: set[str]) -> dict:
    """Return a copy of `creds` where any field in `secret_fields` is masked."""
    if not creds:
        return {}
    out = {}
    for k, v in creds.items():
        if k in secret_fields:
            out[k] = mask(v)
        else:
            out[k] = v
    return out
