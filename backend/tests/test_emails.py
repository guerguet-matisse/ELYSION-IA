import json
from datetime import timedelta
from types import SimpleNamespace as NS
import pytest
from cryptography.fernet import Fernet
from fakegraph import BASE, LOGIN, FakeGraph, ago, person
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant, rotate_secrets
from app.connectors.microsoft365.graph import GraphAuthError, GraphClient, GraphError, get_graph_factory
from app.core.config import Settings, get_settings
from app.models import (AuditLog, DataSource, Document, DocumentChunk, Email, EmailAttachment, IndexingJob, Permission, Role,
                        Tenant, User)
from app.security.auth import hash_password
from app.security.sessions import now
from app.security.vault import Vault, VaultError
from app.services.ai.base import AIError
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider
from app.services.emails.indexer import body_text
from app.services.rag.answer import NO_RESULT

KEY, PW = "k" * 40, "S3cret!pass"
V1, V2, V3 = Fernet.generate_key().decode(), Fernet.generate_key().decode(), Fernet.generate_key().decode()
AZ, CID = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
PAY = {"name": "Boîtes", "azure_tenant_id": AZ, "client_id": CID, "client_secret": "client-secret-ok",
       "mailboxes": ["Alice@corp.test", "bob@corp.test"], "days": 90}
ALICE, BOB = "alice@corp.test", "bob@corp.test"


def settings(**kw):
    return Settings(secret_key=KEY, deployment_mode="hybrid", vault_keys=V1, graph_base_url=BASE, graph_login_url=LOGIN, **kw)


@pytest.fixture
def mx(client, db):
    fake, llm = FakeGraph(), FakeLLM("Budget validé [1].")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: settings()
    ov[get_embedder] = lambda: FakeEmbedder()
    ov[get_provider] = lambda: llm
    ov[get_graph_factory] = lambda: (lambda src, secret: GraphClient(src.config["azure_tenant_id"], src.config["client_id"], secret,
                                                                    BASE, LOGIN, transport=fake.transport(), sleep=fake.sleeps.append))
    create_tenant(db, "Acme", "a@acme.fr", PW)
    # boîte d'Alice : conversation Orion (2 messages), message avec pièces jointes, brouillon
    fake.add(ALICE, "m1", "Projet Orion - budget", ("dupont@fournisseur.fr", "Jean Dupont"), [(ALICE, "Alice")], ago(5),
             "Bonjour, voici le budget du projet Orion : 12000 euros. Cordialement", conv="orion", cc=[(BOB, "Bob")])
    fake.add(ALICE, "m2", "RE: Projet Orion - budget", (ALICE, "Alice"), [("dupont@fournisseur.fr", "Jean Dupont")], ago(4),
             "Budget Orion validé, merci.", conv="orion")
    fake.add(ALICE, "m3", "Facture septembre", ("compta@martin.fr", "Martin SA"), [(ALICE, "Alice")], ago(3),
             "Facture en pièce jointe.", conv="fact", has_att=True)
    fake.add(ALICE, "m4", "Brouillon", (ALICE, "Alice"), [], ago(1), "pas envoyé", draft=True)
    fake.attach("m3", "a1", "facture.txt", "Facture de septembre : 450 euros, fournisseur Martin.".encode())
    fake.attach("m3", "a2", "logo.png", b"\x89PNG", ctype="image/png")
    fake.attach("m3", "a3", "gros.pdf", b"%PDF", size=60 * 1024 * 1024, ctype="application/pdf")
    fake.attach("m3", "a4", "inline.txt", b"x", inline=True)
    fake.add(BOB, "b1", "Confidentiel RH", ("rh@corp.test", "RH"), [(BOB, "Bob")], ago(2),
             "Dossier disciplinaire : sanction prévue pour un salarié.", conv="rh")
    return NS(c=client, fake=fake, llm=llm, db=db, ov=ov)


def login(c, email, pw=PW, tenant="Acme"):
    r = c.post("/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def add_user(db, email, role, perms):
    t = db.query(Tenant).one()
    r = db.query(Role).filter_by(tenant_id=t.id, name=role).first()
    if not r:
        r = Role(tenant_id=t.id, name=role); db.add(r); db.flush()
        for p in perms: db.add(Permission(role_id=r.id, code=p))
    db.add(User(tenant_id=t.id, email=email, password_hash=hash_password(PW), roles=[r])); db.commit()


def users(mx):
    for e, role in ((ALICE, "mailuser"), (BOB, "mailuser"), ("carol@corp.test", "docsonly")):
        add_user(mx.db, e, role, ["emails:read", "docs:read", "chat:use"] if role == "mailuser" else ["docs:read", "chat:use"])


def source(mx, **over):
    h = login(mx.c, "a@acme.fr")
    r = mx.c.post("/api/v1/data-sources/m365", headers=h, json={**PAY, **over})
    assert r.status_code == 201, r.text
    return r.json()["id"], h


def run(mx, sid, h):
    r = mx.c.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- coffre de secrets ----------
def test_vault_roundtrip_rotation_and_errors(mx, db):
    v = Vault([V1])
    tok = v.encrypt("s3cr3t")
    assert "s3cr3t" not in tok and v.encrypt("s3cr3t") != tok and v.decrypt(tok) == "s3cr3t"
    new = Vault([V2, V1])
    assert new.decrypt(tok) == "s3cr3t"  # l'ancienne clé déchiffre encore
    rot = new.rotate(tok)
    assert Vault([V2]).decrypt(rot) == "s3cr3t"
    with pytest.raises(VaultError):
        Vault([V1]).decrypt(rot)  # la clé retirée ne suffit plus
    with pytest.raises(VaultError):
        Vault([V3]).decrypt(tok)
    for bad in ([], ["pas-une-clé"]):
        with pytest.raises(VaultError):
            Vault(bad)
    sid, h = source(mx)
    src = db.get(DataSource, sid)
    before = src.secret_ref
    assert rotate_secrets(db, Vault([V2, V1])) == 1 and src.secret_ref != before
    assert Vault([V2]).decrypt(src.secret_ref) == "client-secret-ok"


# ---------- client Graph ----------
def gc(fake, secret="client-secret-ok"):
    return GraphClient(AZ, CID, secret, BASE, LOGIN, transport=fake.transport(), sleep=fake.sleeps.append)


def test_graph_token_cache_refresh_throttle_and_readonly(mx):
    f = mx.fake
    g = gc(f)
    assert len(list(g.list_messages(ALICE, now() - timedelta(days=90), 100))) == 4  # 2 pages de 2
    g.get_message(ALICE, "m1"); g.list_attachments(ALICE, "m3")
    assert f.token_calls == 1  # un seul jeton réutilisé
    f.expire_once = True
    g.get_message(ALICE, "m1")
    assert f.token_calls == 2  # 401 → nouveau jeton, requête rejouée
    f.throttle = 2
    g.get_message(ALICE, "m2")
    assert f.sleeps == [1.0, 1.0]  # Retry-After respecté
    f.throttle = 99
    with pytest.raises(GraphError):
        g.get_message(ALICE, "m2")  # nombre de tentatives borné
    assert {m for m, u in f.calls if "graph.test" in u} == {"GET"}  # lecture seule


def test_graph_errors_and_ssrf_guard(mx):
    f = mx.fake
    with pytest.raises(GraphAuthError):
        gc(f, "mauvais-secret").token()
    f.fail[BOB] = 403
    with pytest.raises(GraphError) as e:
        gc(f).get_message(BOB, "b1")
    assert e.value.status == 403
    f.evil_next = True
    with pytest.raises(GraphError, match="URL Graph inattendue"):
        list(gc(f).list_messages(ALICE, now() - timedelta(days=90), 100))  # le jeton ne part jamais vers un autre hôte
    assert not any("evil.test" in u for _, u in f.calls)


def test_body_text_html_and_blank():
    assert body_text({"contentType": "html", "content": "<p>Bonjour</p><script>x()</script><div>Le <b>budget</b></div>"}) == "Bonjour\nLe budget"
    assert body_text(None) == "" and body_text({"content": "a\r\n\r\n  \nb"}) == "a\nb"


# ---------- création de source & secrets ----------
def test_create_source_validation_and_secret_handling(mx, db):
    h = login(mx.c, "a@acme.fr")
    bad = lambda **kw: mx.c.post("/api/v1/data-sources/m365", headers=h, json={**PAY, **kw}).status_code
    assert bad(client_id="pas-un-guid") == 422 and bad(mailboxes=["pas-un-mail"]) == 422 and bad(mailboxes=[]) == 422
    assert bad(client_secret="court") == 422 and bad(extra_acl=["n'importe quoi"]) == 422 and bad(days=0) == 422
    mx.ov[get_settings] = lambda: Settings(secret_key=KEY, deployment_mode="hybrid", vault_keys="")
    assert bad() == 400  # coffre non configuré : refus explicite, jamais de secret en clair
    mx.ov[get_settings] = lambda: settings()
    r = mx.c.post("/api/v1/data-sources/m365", headers=h, json=PAY)
    assert r.status_code == 201 and "client-secret-ok" not in r.text and "secret" not in json.dumps(r.json()["config"]).lower()
    assert r.json()["config"]["mailboxes"] == [ALICE, BOB]  # normalisées en minuscules
    src = db.query(DataSource).one()
    assert src.secret_ref and "client-secret-ok" not in src.secret_ref and Vault([V1]).decrypt(src.secret_ref) == "client-secret-ok"
    assert mx.c.put(f"/api/v1/data-sources/{src.id}/secret", headers=h, json={"client_secret": "nouveau-secret-123"}).status_code == 204
    assert Vault([V1]).decrypt(src.secret_ref) == "nouveau-secret-123"
    assert "client-secret-ok" not in json.dumps([a.detail for a in db.query(AuditLog)]) and "nouveau-secret" not in json.dumps([a.detail for a in db.query(AuditLog)])
    assert "source.secret_update" in [a.action for a in db.query(AuditLog)]
    add_user(db, "e@acme.fr", "emp", ["emails:read"])
    assert mx.c.post("/api/v1/data-sources/m365", headers=login(mx.c, "e@acme.fr"), json=PAY).status_code == 403


# ---------- indexation ----------
def test_index_flow_incremental_changes_and_deletions(mx, db):
    sid, h = source(mx)
    j = run(mx, sid, h)
    st = j["stats"]
    assert j["status"] == "done" and st["scanned"] == 4 and st["indexed"] == 4 and st["attachments"] == 1
    assert st["errors"] == 1 and st["embedded"] > 0 and st["embed_pending"] == 0  # gros.pdf refusé, pas d'abandon global
    docs = {d.source_uid: d for d in db.query(Document)}
    d1 = docs[f"{ALICE}|m1"]
    assert d1.acl == [f"mail:{ALICE}"] and d1.meta["kind"] == "email" and d1.path.startswith(f"mail://{ALICE}/") and d1.title == "Projet Orion - budget"
    assert f"{ALICE}|m4" not in docs  # brouillon ignoré
    e1 = db.query(Email).filter_by(source_uid=f"{ALICE}|m1").one()
    assert e1.sender == "dupont@fournisseur.fr" and {r["address"] for r in e1.recipients} == {ALICE, BOB} and e1.thread_id == "orion"
    atts = {a.filename: a for a in db.query(EmailAttachment)}
    assert set(atts) == {"facture.txt", "logo.png", "gros.pdf"} and atts["logo.png"].document_id is None  # inline ignorée
    assert db.get(Document, atts["facture.txt"].document_id).meta["kind"] == "email_attachment"
    assert db.get(Document, atts["gros.pdf"].document_id).index_state == "error"
    c0 = db.query(DocumentChunk).join(Document).filter(Document.source_uid == f"{ALICE}|m1").order_by(DocumentChunk.position).first()
    assert "De: Jean Dupont <dupont@fournisseur.fr>" in c0.content and "12000 euros" in c0.content
    # 2e passage : rien n'est retéléchargé
    mx.fake.calls.clear()
    st = run(mx, sid, h)["stats"]
    assert st["unchanged"] == 4 and st["indexed"] == 0 and mx.fake.get_calls(r"/messages/[^/?]+(\?|$)") == []
    assert mx.fake.get_calls(r"/attachments") == []
    # message modifié → réindexé (pièces jointes recréées)
    m3 = next(m for m in mx.fake.boxes[ALICE] if m["id"] == "m3")
    m3["body"]["content"] = "Facture corrigée."; m3["lastModifiedDateTime"] = ago(0, 1)
    st = run(mx, sid, h)["stats"]
    assert st["indexed"] == 1 and st["unchanged"] == 3
    assert db.query(EmailAttachment).count() == 3 and "corrigée" in db.query(Email).filter_by(source_uid=f"{ALICE}|m3").one().body
    # suppression dans la boîte (avec pièces jointes) → supprimé de l'index, chunks compris
    mx.fake.remove(ALICE, "m3"); mx.fake.remove(ALICE, "m2")
    st = run(mx, sid, h)["stats"]
    assert st["deleted"] == 2 and db.query(EmailAttachment).count() == 0
    assert db.query(Document).filter(Document.source_uid.like(f"{ALICE}|m3%")).count() == 0
    assert db.query(DocumentChunk).filter(~DocumentChunk.document_id.in_(db.query(Document.id))).count() == 0


def test_window_retention_and_truncation_guard(mx, db):
    mx.fake.add(ALICE, "old", "Vieux message", ("x@y.fr", ""), [(ALICE, "")], ago(80), "ancien contenu", conv="o")
    sid, h = source(mx)
    run(mx, sid, h)
    assert db.query(Email).filter_by(source_uid=f"{ALICE}|old").count() == 1
    src = db.get(DataSource, sid); src.config = {**src.config, "days": 30}; db.commit()  # le message de 80 j sort de la fenêtre
    mx.fake.remove(ALICE, "m2")
    st = run(mx, sid, h)["stats"]
    assert st["deleted"] == 1 and db.query(Email).filter_by(source_uid=f"{ALICE}|old").count() == 1  # ancien conservé
    mx.ov[get_settings] = lambda: settings(mail_max_per_mailbox=2)  # liste tronquée : on ne supprime rien
    mx.fake.remove(ALICE, "m1")
    j = run(mx, sid, h)
    assert j["stats"]["deleted"] == 0 and "limite" in j["error"] and db.query(Email).filter_by(source_uid=f"{ALICE}|m1").count() == 1


def test_mailbox_error_and_auth_failure_never_delete(mx, db):
    sid, h = source(mx)
    run(mx, sid, h)
    n_docs = db.query(Document).count()
    mx.fake.fail[BOB] = 403
    j = run(mx, sid, h)
    assert j["status"] == "done" and j["stats"]["mailbox_errors"] == 1 and BOB in j["error"] and db.query(Document).count() == n_docs
    mx.fake.secret = "autre-secret-azure"  # secret expiré / révoqué côté Azure
    j = run(mx, sid, h)
    assert j["status"] == "failed" and "Identifiants Azure" in j["error"] and db.query(Document).count() == n_docs
    mx.ov[get_settings] = lambda: settings(); db.get(DataSource, sid).secret_ref = Vault([V3]).encrypt("x" * 12); db.commit()
    assert mx.c.post(f"/api/v1/data-sources/{sid}/index", headers=h).status_code == 400  # clé de coffre changée : message clair


def test_graph_is_read_only_end_to_end(mx):
    sid, h = source(mx); run(mx, sid, h)
    assert {m for m, u in mx.fake.calls if "graph.test" in u} == {"GET"}
    assert all(m == "POST" for m, u in mx.fake.calls if "login.test" in u)


# ---------- droits : boîte, permission, ACL supplémentaires ----------
def test_mail_visibility_by_mailbox_and_permission(mx, db):
    users(mx); sid, ha = source(mx); run(mx, sid, ha)
    h_alice, h_bob, h_carol = login(mx.c, ALICE), login(mx.c, BOB), login(mx.c, "carol@corp.test")
    subj = lambda r: sorted(x["subject"] for x in r.json())
    assert subj(mx.c.get("/api/v1/emails", headers=h_alice)) == ["Facture septembre", "Projet Orion - budget", "RE: Projet Orion - budget"]
    assert subj(mx.c.get("/api/v1/emails", headers=h_bob)) == ["Confidentiel RH"]  # Bob est en copie de m1 mais ce n'est pas sa boîte
    assert mx.c.get("/api/v1/emails", headers=h_carol).status_code == 403  # pas emails:read
    assert mx.c.get("/api/v1/emails", headers=ha).json() == []  # l'admin n'a pas de passe-droit sur les boîtes
    eid = mx.c.get("/api/v1/emails", headers=h_alice).json()[0]["id"]
    assert mx.c.get(f"/api/v1/emails/{eid}", headers=h_bob).status_code == 404
    assert mx.c.get(f"/api/v1/emails/{eid}", headers=ha).status_code == 404
    # la recherche/les documents suivent la même règle
    paths = lambda h, q: [x["path"] for x in mx.c.get("/api/v1/search", headers=h, params={"q": q}).json()["hits"]]
    assert any(p.startswith("mail://alice") for p in paths(h_alice, "budget projet Orion"))
    assert not any(p.startswith("mail://") for p in paths(h_bob, "budget projet Orion"))
    assert paths(h_carol, "budget projet Orion") == [] and paths(ha, "budget projet Orion") == []
    assert not any(d["path"].startswith("mail://") for d in mx.c.get("/api/v1/documents", headers=h_carol).json())
    doc = next(d for d in mx.c.get("/api/v1/documents", headers=h_alice).json() if d["path"].startswith("mail://alice"))
    assert mx.c.get(f"/api/v1/documents/{doc['id']}/chunks", headers=h_alice).status_code == 200
    assert mx.c.get(f"/api/v1/documents/{doc['id']}/chunks", headers=h_carol).status_code == 404
    assert mx.c.get(f"/api/v1/documents/{doc['id']}/chunks", headers=h_bob).status_code == 404


def test_extra_acl_shared_mailbox_resync_without_refetch(mx, db):
    users(mx); add_user(db, "dir@corp.test", "direction", ["emails:read"])
    sid, ha = source(mx); run(mx, sid, ha)
    hd = login(mx.c, "dir@corp.test")
    assert mx.c.get("/api/v1/emails", headers=hd).json() == []
    src = db.get(DataSource, sid); src.config = {**src.config, "extra_acl": ["role:direction"]}; db.commit()
    mx.fake.calls.clear()
    st = run(mx, sid, ha)["stats"]
    assert st["unchanged"] == 4 and mx.fake.get_calls(r"/messages/[^/?]+(\?|$)") == []  # droits resynchronisés sans retélécharger
    assert len(mx.c.get("/api/v1/emails", headers=hd).json()) == 4
    src.config = {**src.config, "extra_acl": []}; db.commit(); run(mx, sid, ha)
    assert mx.c.get("/api/v1/emails", headers=hd).json() == []  # retrait immédiat au passage suivant


# ---------- recherche structurée & détail ----------
def test_email_filters_detail_and_audit(mx, db):
    users(mx); sid, ha = source(mx); run(mx, sid, ha)
    h = login(mx.c, ALICE)
    q = lambda **p: sorted(x["subject"] for x in mx.c.get("/api/v1/emails", headers=h, params=p).json())
    assert q(sender="dupont") == ["Projet Orion - budget"] and q(sender="DUPONT") == ["Projet Orion - budget"]
    assert q(recipient="dupont@fournisseur") == ["RE: Projet Orion - budget"]
    assert q(subject="orion") == ["Projet Orion - budget", "RE: Projet Orion - budget"]
    assert q(sender="%") == [] and q(subject="_") == []  # jokers LIKE neutralisés
    assert q(date_from=ago(3, 12)) == ["Facture septembre"] and q(date_to=ago(4, 12)) == ["Projet Orion - budget"]
    assert len(mx.c.get("/api/v1/emails", headers=h, params={"limit": 1}).json()) == 1
    assert mx.c.get("/api/v1/emails", headers=h, params={"limit": 500}).status_code == 422
    first = mx.c.get("/api/v1/emails", headers=h, params={"subject": "Orion"}).json()[0]  # le plus récent d'abord
    assert first["subject"] == "RE: Projet Orion - budget" and first["to"] == ["dupont@fournisseur.fr"]
    d = mx.c.get(f"/api/v1/emails/{first['id']}", headers=h).json()
    assert "validé" in d["body"] and [t["subject"] for t in d["thread"]] == ["Projet Orion - budget"] and d["document_id"]
    inv = next(x for x in mx.c.get("/api/v1/emails", headers=h, params={"subject": "Facture"}).json())
    att = mx.c.get(f"/api/v1/emails/{inv['id']}", headers=h).json()["attachment_list"]
    assert {a["filename"]: a["searchable"] for a in att} == {"facture.txt": True, "logo.png": False, "gros.pdf": True}
    assert inv["attachments"] == 3 and "email.read" in [a.action for a in db.query(AuditLog)]


# ---------- RAG sur les e-mails ----------
def test_chat_rag_over_emails_respects_mailboxes(mx, db):
    users(mx); sid, ha = source(mx); run(mx, sid, ha)
    def ask(h, text):
        cid = mx.c.post("/api/v1/conversations", headers=h).json()["id"]
        return mx.c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": text}).json()
    r = ask(login(mx.c, ALICE), "Résume les échanges sur le projet Orion")
    sent = mx.llm.seen[-1][-1].content
    assert "12000 euros" in sent and "Budget Orion validé" in sent and any(s["path"].startswith("mail://alice") for s in r["sources"])
    n = len(mx.llm.seen)
    r = ask(login(mx.c, BOB), "Résume les échanges sur le projet Orion")
    assert r["content"] == NO_RESULT and len(mx.llm.seen) == n  # rien d'Alice ne part vers le modèle
    ask(login(mx.c, ALICE), "dossier disciplinaire sanction salarié")
    assert all("sanction prévue" not in call[-1].content.split("\n\nQuestion :")[0] for call in mx.llm.seen)  # jamais le courrier de Bob
    mx.llm.is_external = True  # fournisseur externe : boîte non autorisée → rien n'est envoyé
    n = len(mx.llm.seen)
    assert ask(login(mx.c, ALICE), "Résume les échanges sur le projet Orion")["content"] == NO_RESULT and len(mx.llm.seen) == n
    src = db.get(DataSource, sid); src.config = {**src.config, "allow_external": True}; db.commit()
    assert ask(login(mx.c, ALICE), "Résume les échanges sur le projet Orion")["sources"] and len(mx.llm.seen) == n + 1


def test_summarize_thread(mx, db):
    users(mx); sid, ha = source(mx); run(mx, sid, ha)
    h = login(mx.c, ALICE)
    eid = mx.c.get("/api/v1/emails", headers=h, params={"subject": "Orion"}).json()[0]["id"]
    mx.llm.answer = "Budget de 12000 € validé [2], voir [1] et [9]."
    r = mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=h)
    assert r.status_code == 200 and r.json()["summary"] == "Budget de 12000 € validé [2], voir [1] et ." and len(r.json()["used"]) == 2
    prompt = mx.llm.seen[-1][-1].content
    assert "12000 euros" in prompt and "Budget Orion validé" in prompt and "disciplinaire" not in prompt
    assert mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=login(mx.c, BOB)).status_code == 404
    assert mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=login(mx.c, "carol@corp.test")).status_code == 403
    mx.llm.is_external = True
    assert mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=h).status_code == 403
    mx.llm.is_external = False
    mx.ov[get_provider] = lambda: type("Down", (), {"name": "d", "is_external": False, "chat": lambda s, m: (_ for _ in ()).throw(AIError("x"))})()
    assert mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=h).status_code == 503
    assert "email.summarize" in [a.action for a in db.query(AuditLog)]


def test_summarize_respects_context_budget(mx, db):
    users(mx)
    for i in range(6):
        mx.fake.add(ALICE, f"long{i}", f"Long {i}", ("x@y.fr", ""), [(ALICE, "")], ago(0, 10 - i), "mot " * 600, conv="long")
    sid, ha = source(mx); run(mx, sid, ha)
    mx.ov[get_settings] = lambda: settings(llm_context_tokens=1500, llm_reserve_tokens=300)
    h = login(mx.c, ALICE)
    eid = mx.c.get("/api/v1/emails", headers=h, params={"subject": "Long"}).json()[0]["id"]
    r = mx.c.post(f"/api/v1/emails/{eid}/summarize", headers=h).json()
    assert 1 <= len(r["used"]) < 6 and r["used"][-1]["subject"] == "Long 5"  # on garde les plus récents


# ---------- suppression d'une source ----------
def test_delete_source_removes_everything(mx, db):
    users(mx); sid, ha = source(mx); run(mx, sid, ha)
    assert mx.c.delete(f"/api/v1/data-sources/{sid}", headers=login(mx.c, ALICE)).status_code == 403
    assert mx.c.delete(f"/api/v1/data-sources/{sid}", headers=ha).status_code == 204
    for m in (DataSource, Document, DocumentChunk, Email, EmailAttachment, IndexingJob):
        assert db.query(m).count() == 0, m.__name__
    assert "source.delete" in [a.action for a in db.query(AuditLog)]


def test_permission_layer_blocks_even_when_acl_allows(mx, db):
    """ACL de source ouverte au rôle « docsonly » (qui n'a pas emails:read) : la permission doit quand même bloquer."""
    users(mx); sid, ha = source(mx, extra_acl=["role:docsonly"]); run(mx, sid, ha)
    hc = login(mx.c, "carol@corp.test")
    assert mx.c.get("/api/v1/emails", headers=hc).status_code == 403
    assert not any(d["path"].startswith("mail://") for d in mx.c.get("/api/v1/documents", headers=hc).json())
    assert not any(h["path"].startswith("mail://") for h in mx.c.get("/api/v1/search", headers=hc, params={"q": "budget projet Orion"}).json()["hits"])
    admin_view = mx.c.get("/api/v1/documents", headers=login(mx.c, ALICE)).json()
    did = next(d["id"] for d in admin_view if d["path"].startswith("mail://alice"))
    assert mx.c.get(f"/api/v1/documents/{did}/chunks", headers=hc).status_code == 404
    cid = mx.c.post("/api/v1/conversations", headers=hc).json()["id"]
    n = len(mx.llm.seen)
    r = mx.c.post(f"/api/v1/conversations/{cid}/messages", headers=hc, json={"content": "budget du projet Orion"}).json()
    assert r["content"] == NO_RESULT and len(mx.llm.seen) == n


def test_azure_unreachable_fails_cleanly_and_keeps_index(mx, db):
    sid, h = source(mx); run(mx, sid, h)
    n = db.query(Document).count()
    mx.fake.down = True
    j = run(mx, sid, h)  # 200 + job « failed » (et non une erreur 500), index intact
    assert j["status"] == "failed" and "injoignable" in j["error"] and db.query(Document).count() == n
    assert db.query(IndexingJob).filter_by(status="running").count() == 0
    mx.fake.down = False
    assert run(mx, sid, h)["status"] == "done"  # reprise normale


def test_cloud_connector_blocked_in_onprem_mode(mx, db):
    h = login(mx.c, "a@acme.fr")
    mx.ov[get_settings] = lambda: Settings(secret_key=KEY, vault_keys=V1)  # on-premise par défaut
    r = mx.c.post("/api/v1/data-sources/m365", headers=h, json=PAY)
    assert r.status_code == 403 and "on-premise" in r.json()["detail"] and db.query(DataSource).count() == 0
    mx.ov[get_settings] = lambda: settings()  # hybride : autorisé
    sid, _ = source(mx)
    mx.fake.calls.clear()
    mx.ov[get_settings] = lambda: Settings(secret_key=KEY, vault_keys=V1, graph_base_url=BASE, graph_login_url=LOGIN)
    assert mx.c.post(f"/api/v1/data-sources/{sid}/index", headers=h).status_code == 403 and mx.fake.calls == []  # aucun appel sortant
    mx.ov[get_settings] = lambda: Settings(secret_key=KEY, vault_keys=V1, graph_base_url=BASE, graph_login_url=LOGIN, allow_cloud_connectors=True)
    assert mx.c.post(f"/api/v1/data-sources/{sid}/index", headers=h).status_code == 200  # dérogation explicite
