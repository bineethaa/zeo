import importlib, os, sys, asyncio, uuid
from pathlib import Path
BACKEND_DIR=Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path: sys.path.insert(0,str(BACKEND_DIR))
import pytest
from cryptography.fernet import Fernet

def reload_crypto(monkeypatch,keys,active="v1",app_env="test"):
    monkeypatch.setenv("FIELD_ENCRYPTION_KEYS",keys);monkeypatch.setenv("FIELD_ENCRYPTION_ACTIVE_VERSION",active);monkeypatch.setenv("APP_ENV",app_env)
    import field_encryption;return importlib.reload(field_encryption)

def test_authenticated_encryption_has_version_no_plaintext_and_detects_tamper(monkeypatch):
    key=Fernet.generate_key().decode(); crypto=reload_crypto(monkeypatch,f"v1:{key}")
    secret="https://provider.invalid/sensitive-token"; encrypted=crypto.encrypt_field(secret)
    assert encrypted.startswith("mgenc:v1:") and secret not in encrypted and crypto.decrypt_field(encrypted)==secret
    with pytest.raises(ValueError): crypto.decrypt_field(encrypted[:-2]+"xx")
    with pytest.raises(ValueError): crypto.decrypt_field(secret)

def test_key_rotation_decrypts_old_and_encrypts_active_new(monkeypatch):
    old,new=Fernet.generate_key().decode(),Fernet.generate_key().decode();crypto=reload_crypto(monkeypatch,f"v1:{old},v2:{new}","v1")
    old_ct=crypto.encrypt_field("old-secret")
    crypto=reload_crypto(monkeypatch,f"v1:{old},v2:{new}","v2")
    assert crypto.decrypt_field(old_ct)=="old-secret"
    new_ct=crypto.encrypt_field("new-secret");assert new_ct.startswith("mgenc:v2:") and crypto.decrypt_field(new_ct)=="new-secret"
    rotated=crypto.encrypt_field(crypto.decrypt_field(old_ct),crypto.active_version())
    assert rotated.startswith("mgenc:v2:") and crypto.decrypt_field(rotated)=="old-secret"
    assert crypto.encrypt_field(crypto.decrypt_field(rotated),crypto.active_version()).startswith("mgenc:v2:")

def test_production_without_key_fails_closed(monkeypatch):
    monkeypatch.delenv("FIELD_ENCRYPTION_KEYS",raising=False);monkeypatch.setenv("APP_ENV","production")
    import field_encryption;crypto=importlib.reload(field_encryption)
    with pytest.raises(RuntimeError): crypto.encrypt_field("secret")

def test_unknown_retired_version_and_plaintext_fail_closed(monkeypatch):
    old,new=Fernet.generate_key().decode(),Fernet.generate_key().decode();crypto=reload_crypto(monkeypatch,f"v1:{old},v2:{new}","v1")
    ciphertext=crypto.encrypt_field("rotate-me")
    crypto=reload_crypto(monkeypatch,f"v2:{new}","v2")
    with pytest.raises(RuntimeError): crypto.decrypt_field(ciphertext)
    with pytest.raises(ValueError): crypto.decrypt_field("https://plaintext.invalid")

def test_production_config_validator_reports_names_not_values(monkeypatch):
    key=Fernet.generate_key().decode();crypto=reload_crypto(monkeypatch,f"v1:{key}","v1","production")
    import validate_production_config as validator;importlib.reload(validator)
    env={"APP_ENV":"production","MONGO_URL":"mongodb://db","DB_NAME":"m","JWT_SECRET":"x"*64,"INTEGRATION_ENCRYPTION_KEY":key,"FIELD_ENCRYPTION_KEYS":f"v1:{key}","FIELD_ENCRYPTION_ACTIVE_VERSION":"v1","CORS_ORIGINS":"http://unsafe.example"}
    errors=validator.validate(env);assert "invalid:CORS_ORIGINS" in errors and key not in str(errors)

def test_reconciliation_formula_handles_refunds():
    total_minor=11800;payments=[{"amount_minor":10000,"refunded_minor":2500},{"amount_minor":1800}]
    net=sum(x["amount_minor"]-x.get("refunded_minor",0) for x in payments);balance=total_minor-net
    assert net==9300 and balance==2500

def test_database_migration_rotation_idempotency_and_integrity(monkeypatch):
    from db import db
    old,new=Fernet.generate_key().decode(),Fernet.generate_key().decode();prefix=f"phase9_{uuid.uuid4().hex}"
    async def scenario():
        crypto=reload_crypto(monkeypatch,f"v1:{old},v2:{new}","v1")
        old_ct=crypto.encrypt_field("https://old.invalid/secret")
        crypto=reload_crypto(monkeypatch,f"v1:{old},v2:{new}","v2")
        active_ct=crypto.encrypt_field("https://active.invalid/secret")
        await db.consultation_meetings.insert_many([
          {"meeting_id":prefix+"_plain","appointment_id":prefix+"_a","join_url":"https://plain.invalid/secret","host_url":None},
          {"meeting_id":prefix+"_old","appointment_id":prefix+"_b","join_url":old_ct,"host_url":None},
          {"meeting_id":prefix+"_active","appointment_id":prefix+"_c","join_url":active_ct,"host_url":None},
        ])
        try:
            import deployment_migrations as migration;importlib.reload(migration)
            fixture_filter={"meeting_id":{"$regex":f"^{prefix}"}}
            first=await migration.encrypt_consultation_urls(fixture_filter);second=await migration.encrypt_consultation_urls(fixture_filter)
            rows=await db.consultation_meetings.find({"meeting_id":{"$regex":f"^{prefix}"}},{"_id":0}).to_list(10)
            assert first["migrated"]>=2 and second["migrated"]==0
            assert all(row["join_url"].startswith("mgenc:v2:") for row in rows)
            assert {crypto.decrypt_field(row["join_url"]) for row in rows}=={"https://plain.invalid/secret","https://old.invalid/secret","https://active.invalid/secret"}
            healthy=await migration.consultation_encryption_integrity(fixture_filter);assert healthy["ok"] is True
            await db.consultation_meetings.update_one({"meeting_id":prefix+"_active"},{"$set":{"join_url":"mgenc:v2:tampered"}})
            broken=await migration.consultation_encryption_integrity(fixture_filter);assert broken["ok"] is False and broken["tampered_or_unknown"]==1
        finally: await db.consultation_meetings.delete_many({"meeting_id":{"$regex":f"^{prefix}"}})
    asyncio.run(scenario())
