import pytest
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, DataSource, Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider
from app.services.documents.compare import changes_text, diff

V1 = "CONTRAT DE PRESTATION\nClient : Dupont SA\nMontant : 12 000 euros\nDurée : 3 ans\nClause de confidentialité.\n" + "\n".join(f"Article {i}" for i in range(20))
V2 = "CONTRAT DE PRESTATION\nClient : Dupont SA\nMontant : 15 000 euros\nDurée : 3 ans\nClause de confidentialité.\n" + "\n".join(f"Article {i}" for i in range(20)) + "\nClause de résiliation anticipée."


def test_diff_engine():
    d = diff(V1, V2)
    assert d["added"] == 2 and d["removed"] == 1 and 0.8 < d["similarity"] < 1
    ops = [(b["op"], b["text"]) for b in d["blocks"]]
    assert ("del", "Montant : 12 000 euros") in ops and ("add", "Montant : 15 000 euros") in ops and ("add", "Clause de résiliation anticipée.") in ops
    assert any(o == "skip" for o, _ in ops)  # longues parties identiques repliées
    same = diff(V1, V1 + "\n\n  ")
    assert same["added"] == same["removed"] == 0 and same["similarity"] == 1 and [b["op"] for b in same["blocks"]] == ["skip"]
    assert changes_text(d, 1000).splitlines() == ["- Montant : 12 000 euros", "+ Montant : 15 000 euros", "+ Clause de résiliation anticipée."]
    assert "tronquées" in changes_text(d, 30)


@pytest.fixture
def env(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    (root / "contrat_v1.txt").write_text(V1, encoding="utf-8"); (root / "contrat_v2.txt").write_text(V2, encoding="utf-8")
    llm = FakeLLM("- Montant passé de 12 000 à 15 000 euros\n- Ajout d'une clause de résiliation")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)])
    ov[get_embedder] = lambda: FakeEmbedder(); ov[get_provider] = lambda: llm
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    h = login(client, "a@acme.fr")
    sid = client.post("/api/v1/data-sources", headers=h, json={"name": "C", "root": str(root), "acl": ["role:admin", "role:compta"]}).json()["id"]
    client.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    ids = {d["title"]: d["id"] for d in client.get("/api/v1/documents", headers=h).json()}
    return client, h, ids, llm, sid


def login(c, email):
    t = c.post("/api/v1/auth/login", json={"tenant": "Acme", "email": email, "password": "S3cret!pass"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def user(db, email, role, perms):
    t = db.query(Tenant).one(); r = Role(tenant_id=t.id, name=role); db.add(r); db.flush()
    for p in perms: db.add(Permission(role_id=r.id, code=p))
    db.add(User(tenant_id=t.id, email=email, password_hash=hash_password("S3cret!pass"), roles=[r])); db.commit()


def test_compare_and_summarize(env, db):
    c, h, ids, llm, _ = env
    r = c.post("/api/v1/documents/compare", headers=h, json={"a": ids["contrat_v1"], "b": ids["contrat_v2"]}).json()
    assert r["added"] == 2 and r["removed"] == 1 and r["summary"] is None and r["a"]["title"] == "contrat_v1" and llm.seen == []
    r = c.post("/api/v1/documents/compare", headers=h, json={"a": ids["contrat_v1"], "b": ids["contrat_v2"], "summarize": True}).json()
    assert "15 000" in r["summary"]
    sent = llm.seen[-1][-1].content
    assert "- Montant : 12 000 euros" in sent and "+ Clause de résiliation" in sent and "Article 7" not in sent  # seulement les changements
    assert "document.compare" in [a.action for a in db.query(AuditLog)]
    assert c.post("/api/v1/documents/compare", headers=h, json={"a": ids["contrat_v1"], "b": ids["contrat_v1"]}).status_code == 400


def test_compare_respects_acl_and_permissions(env, db):
    c, h, ids, llm, sid = env
    user(db, "x@acme.fr", "autre", ["docs:read", "chat:use"])
    user(db, "r@acme.fr", "compta", ["docs:read"])
    body = {"a": ids["contrat_v1"], "b": ids["contrat_v2"], "summarize": True}
    assert c.post("/api/v1/documents/compare", headers=login(c, "x@acme.fr"), json=body).status_code == 404  # pas d'accès au document
    hr = login(c, "r@acme.fr")
    assert c.post("/api/v1/documents/compare", headers=hr, json={**body, "summarize": False}).status_code == 200
    assert c.post("/api/v1/documents/compare", headers=hr, json=body).status_code == 403  # résumé IA : chat:use requis
    llm.is_external = True
    assert c.post("/api/v1/documents/compare", headers=h, json=body).status_code == 403  # source non autorisée à sortir
    s = db.get(DataSource, sid); s.config = {**s.config, "allow_external": True}; db.commit()
    assert c.post("/api/v1/documents/compare", headers=h, json=body).status_code == 200
