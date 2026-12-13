from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider


def login(c, email):
    t = c.post("/api/v1/auth/login", json={"tenant": "Acme", "email": email, "password": "S3cret!pass"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def test_dashboard_personal_vs_org(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    (root / "a.txt").write_text("Procédure de maintenance", encoding="utf-8"); (root / "b.txt").write_text("Facture septembre", encoding="utf-8")
    (root / "casse.pdf").write_bytes(b"pas un pdf")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)])
    ov[get_embedder] = lambda: FakeEmbedder(); ov[get_provider] = lambda: FakeLLM("ok")
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    t = db.query(Tenant).one(); r = Role(tenant_id=t.id, name="employe"); db.add(r); db.flush()
    for p in ("chat:use", "docs:read"): db.add(Permission(role_id=r.id, code=p))
    db.add(User(tenant_id=t.id, email="e@acme.fr", password_hash=hash_password("S3cret!pass"), roles=[r])); db.commit()
    h, he = login(client, "a@acme.fr"), login(client, "e@acme.fr")
    sid = client.post("/api/v1/data-sources", headers=h, json={"name": "S", "root": str(root), "acl": ["role:admin"]}).json()["id"]
    client.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    cid = client.post("/api/v1/conversations", headers=he).json()["id"]
    for q in ("bonjour", "merci"):
        client.post(f"/api/v1/conversations/{cid}/messages", headers=he, json={"content": q})
    client.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "e@acme.fr", "password": "mauvais!pass1"})
    d = client.get("/api/v1/dashboard", headers=h).json()
    assert d["documents"] == {"files": 3, "emails": 0, "attachments": 0, "errors": 1}
    o = d["org"]
    assert o["users"] == 2 and o["sources"] == 1 and o["questions_7d"] == 2 and o["active_users_7d"] == 1 and o["security_events_7d"] == 1
    assert len(o["activity"]) == 14 and o["activity"][-1]["questions"] == 2 and o["activity"][-1]["logins"] >= 2
    e = client.get("/api/v1/dashboard", headers=he).json()
    assert e["org"] is None  # aucune statistique d'entreprise pour un employé
    assert e["documents"]["files"] == 0  # il ne voit pas les documents réservés à l'admin, même en nombre
    assert e["me"]["conversations"] == 1 and e["me"]["questions_7d"] == 2 and e["me"]["questions_per_day"][-1]["n"] == 2
    assert d["me"]["questions_7d"] == 0
    assert client.get("/api/v1/dashboard").status_code == 401
