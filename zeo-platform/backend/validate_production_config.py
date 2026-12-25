"""Fail-fast production configuration validation; emits names, never values."""
import os
from field_encryption import _keys

def validate(env=None):
    env=env or os.environ; errors=[]
    required=("MONGO_URL","DB_NAME","JWT_SECRET","INTEGRATION_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEYS","FIELD_ENCRYPTION_ACTIVE_VERSION","CORS_ORIGINS")
    for name in required:
        if not env.get(name): errors.append(f"missing:{name}")
    if len(env.get("JWT_SECRET",""))<64: errors.append("weak:JWT_SECRET")
    origins=[x.strip() for x in env.get("CORS_ORIGINS","").split(",") if x.strip()]
    if any(not x.startswith("https://") or "*" in x for x in origins): errors.append("invalid:CORS_ORIGINS")
    if env.get("APP_ENV") in ("production","prod"):
        keys=_keys(); active=env.get("FIELD_ENCRYPTION_ACTIVE_VERSION")
        if active not in keys: errors.append("invalid:FIELD_ENCRYPTION_ACTIVE_VERSION")
    return errors
if __name__=="__main__":
    problems=validate()
    if problems: raise SystemExit("Production configuration invalid: "+",".join(problems))
    print("Production configuration valid")
