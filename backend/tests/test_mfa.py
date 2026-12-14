"""v1.6 : double authentification TOTP."""
import time
import pytest
from fakes import FakeEmbedder
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, User
from app.security import mfa

KEY, PW = "k" * 40, "S3cret!pass"


def test_totp_rfc6238_vectors_and_replay():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # « 12345678901234567890 » (RFC 6238, annexe B)
    assert mfa.code_at(secret, 59 // 30) == "287082"
    assert mfa.code_at(secret, 1111111109 // 30) == "081804"
    assert mfa.code_at(secret, 2000000000 // 30) == "279037"
    t = 1111111109
    st = mfa.verify(secret, "081 804", None, at=t)
    assert st == t // 30
    assert mfa.verify(secret, "081804", st, at=t) is None  # rejeu refusé
    assert mfa.verify(secret, mfa.code_at(secret, t // 30 + 1), st, at=t) == t // 30 + 1  # +30 s toléré
    assert mfa.verify(secret, mfa.code_at(secret, t // 30 + 3), None, at=t) is None
    assert mfa.verify(secret, "12345", None, at=t) is None


@pytest.fixture
def env(client, db):
    box = {"s": Settings(secret_key=KEY)}
    client.app.dependency_overrides[get_settings] = lambda: box["s"]
    create_tenant(db, "Acme", "a@acme.fr", PW)
    return client, db, box


def _login(c, pw=PW):
    return c.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "a@acme.fr", "password": pw})


def _now_code(secret, offset=0):
    return mfa.code_at(secret, int(time.time() // 30) + offset)


def _enroll(c, db, box):
    other = {"Authorization": f"Bearer {_login(c).json()['access_token']}"}  # autre appareil
    h = {"Authorization": f"Bearer {_login(c).json()['access_token']}"}
    r = c.post("/api/v1/auth/mfa/setup", headers=h, json={})
    assert r.status_code == 200 and r.json()["otpauth_uri"].startswith("otpauth://totp/ELYSION:") and "<svg" in r.json()["qr_svg"]
    secret = r.json()["secret"]
    u = db.query(User).one(); db.refresh(u)
    assert secret not in (u.mfa_secret or "") and u.mfa_enabled_at is None  # chiffré, pas encore actif
    assert c.post("/api/v1/auth/mfa/enable", headers=h, json={"code": "000000"}).status_code == 400
    r = c.post("/api/v1/auth/mfa/enable", headers=h, json={"code": _now_code(secret)})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 8
    assert c.get("/api/v1/auth/me", headers=other).status_code == 401  # autres appareils déconnectés
    assert c.get("/api/v1/auth/me", headers=h).status_code == 200
    return secret, r.json()["recovery_codes"], h


def test_enroll_login_with_code_recovery_and_disable(env):
    c, db, box = env
    secret, codes, h = _enroll(c, db, box)
    r = _login(c)
    assert r.status_code == 200 and r.json()["mfa_required"] and r.json()["access_token"] is None
    tok = r.json()["mfa_token"]
    # le jeton intermédiaire n'ouvre rien d'autre
    assert c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": "123456"}).status_code == 401
    r = c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": _now_code(secret, 1)})
    assert r.status_code == 200 and r.json()["access_token"]
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.get("/api/v1/auth/me", headers=h).json()["mfa_enabled"] is True
    # même code rejoué → refusé
    tok = _login(c).json()["mfa_token"]
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": _now_code(secret, 1)}).status_code == 401
    # code de secours : une seule fois
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": codes[0].lower()}).status_code == 200
    tok = _login(c).json()["mfa_token"]
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": codes[0]}).status_code == 401
    assert c.get("/api/v1/auth/mfa", headers=h).json()["recovery_left"] == 7
    acts = {a.action for a in db.query(AuditLog)}
    assert {"mfa.enable", "login.mfa_challenge", "login.mfa_fail", "mfa.recovery_used"} <= acts
    # désactivation : mot de passe + code exigés
    assert c.post("/api/v1/auth/mfa/disable", headers=h, json={"code": codes[1], "password": "faux"}).status_code == 400
    assert c.post("/api/v1/auth/mfa/disable", headers=h, json={"code": codes[1], "password": PW}).status_code == 204
    assert _login(c).json()["access_token"]


def test_mfa_failures_lock_account_and_token_bound_to_password(env):
    c, db, box = env
    secret, _, _ = _enroll(c, db, box)
    box["s"] = Settings(secret_key=KEY, max_failed_logins=3, login_rate_per_min=100)
    tok = _login(c).json()["mfa_token"]
    for _ in range(3):
        assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": "000000"}).status_code == 401
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": _now_code(secret)}).status_code == 401  # verrouillé
    u = db.query(User).one(); db.refresh(u)
    assert u.locked_until is not None
    u.locked_until = None
    from app.security.auth import hash_password
    tok = _login(c).json()["mfa_token"]
    u.password_hash = hash_password("Autre!pass99"); db.commit()  # mot de passe changé entre-temps
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": _now_code(secret, -1)}).status_code == 401
    forged = mfa.challenge_token(u.id, u.tenant_id, "mfa", u.password_hash, Settings(secret_key="z" * 40))
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": forged, "code": _now_code(secret, -1)}).status_code == 401


def test_required_mode_forces_enrollment_and_admin_reset(env):
    c, db, box = env
    box["s"] = Settings(secret_key=KEY, mfa_required=True)
    r = _login(c)
    assert r.json()["mfa_setup"] and not r.json()["access_token"]
    tok = r.json()["mfa_token"]
    assert c.post("/api/v1/auth/mfa", json={"mfa_token": tok, "code": "000000"}).status_code == 401  # mauvais usage du jeton
    secret = c.post("/api/v1/auth/mfa/setup", json={"mfa_token": tok}).json()["secret"]
    r = c.post("/api/v1/auth/mfa/enable", json={"mfa_token": tok, "code": _now_code(secret)})
    assert r.status_code == 200 and r.json()["access_token"] and len(r.json()["recovery_codes"]) == 8
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.post("/api/v1/auth/mfa/disable", headers=h, json={"code": _now_code(secret, 1), "password": PW}).status_code == 403
    uid = db.query(User).one().id
    users = c.get("/api/v1/admin/users", headers=h).json()
    assert users[0]["mfa"] is True
    assert c.post(f"/api/v1/admin/users/{uid}/mfa-reset", headers=h).status_code == 204
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401  # sessions révoquées
    assert _login(c).json()["mfa_setup"] is True  # doit reconfigurer


def test_secret_sealed_with_vault_when_configured(env):
    from cryptography.fernet import Fernet
    s = Settings(secret_key=KEY, vault_keys=Fernet.generate_key().decode())
    blob = mfa.seal("JBSWY3DPEHPK3PXP", s)
    assert blob.startswith("v:") and mfa.unseal(blob, s) == "JBSWY3DPEHPK3PXP"
    with pytest.raises(mfa.MfaError):
        mfa.unseal(blob, Settings(secret_key=KEY, vault_keys=Fernet.generate_key().decode()))
    assert mfa.unseal(mfa.seal("ABC", Settings(secret_key=KEY)), Settings(secret_key=KEY)) == "ABC"
