from app.cli import create_tenant


def login(c, t, e, p):
    return c.post("/api/v1/auth/login", json={"tenant": t, "email": e, "password": p})


def test_health(client):
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    assert client.get("/api/v1/health/ready").status_code == 200


def test_login_and_me(client, db):
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    r = login(client, "Acme", "a@acme.fr", "S3cret!pass")
    assert r.status_code == 200
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["roles"] == ["admin"]


def test_bad_password_and_unknown(client, db):
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    assert login(client, "Acme", "a@acme.fr", "nope").status_code == 401
    assert login(client, "Autre", "a@acme.fr", "S3cret!pass").status_code == 401


def test_me_requires_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer x"}).status_code == 401


def test_tenant_isolation(client, db):
    create_tenant(db, "A", "u@x.fr", "pwd-AAAAAAA")
    create_tenant(db, "B", "u@x.fr", "pwd-BBBBBBB")
    assert login(client, "A", "u@x.fr", "pwd-BBBBBBB").status_code == 401
    assert login(client, "B", "u@x.fr", "pwd-BBBBBBB").status_code == 200


def test_audit_written(client, db):
    from app.models import AuditLog
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    login(client, "Acme", "a@acme.fr", "bad")
    assert db.query(AuditLog).filter_by(action="login.fail").count() == 1
