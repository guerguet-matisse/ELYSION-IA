import io
import shutil
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, DataSource, Document, DocumentChunk, Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider

DEVIS = "Devis n° 2026-118\nClient : Atelier Lumen\nPose de 40 luminaires LED : 6 800 euros HT\nValidité : 30 jours\nAcompte de 30 % à la commande."


@pytest.fixture
def env(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    (root / "procedure.txt").write_text("Procédure de maintenance des machines : graisser les axes chaque mois.", encoding="utf-8")
    llm = FakeLLM("Le devis s'élève à 6 800 euros HT [1].")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)])
    ov[get_embedder] = lambda: FakeEmbedder(); ov[get_provider] = lambda: llm
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    t = db.query(Tenant).one(); r = Role(tenant_id=t.id, name="employe"); db.add(r); db.flush()
    for p in ("chat:use", "docs:read"): db.add(Permission(role_id=r.id, code=p))
    db.add(User(tenant_id=t.id, email="e@acme.fr", password_hash=hash_password("S3cret!pass"), roles=[r])); db.commit()
    ha, he = login(client, "a@acme.fr"), login(client, "e@acme.fr")
    sid = client.post("/api/v1/data-sources", headers=ha, json={"name": "S", "root": str(root), "acl": ["tenant:*"]}).json()["id"]
    client.post(f"/api/v1/data-sources/{sid}/index", headers=ha)
    return client, ha, he, llm


def login(c, email):
    t = c.post("/api/v1/auth/login", json={"tenant": "Acme", "email": email, "password": "S3cret!pass"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def conv(c, h):
    return c.post("/api/v1/conversations", headers=h).json()["id"]


def up(c, h, cid, name="devis.txt", data=DEVIS.encode()):
    return c.post(f"/api/v1/conversations/{cid}/files", headers=h, files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def ask(c, h, cid, q, **kw):
    return c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": q, **kw}).json()


def test_answer_from_attached_file_in_every_mode(env, db):
    c, ha, he, llm = env
    cid = conv(c, he)
    r = up(c, he, cid)
    assert r.status_code == 201 and r.json()["filename"] == "devis.txt" and r.json()["chunks"] == 1 and r.json()["ocr"] is False
    for mode in ({}, {"use_documents": False}, {"general_fallback": True}):  # Auto, Général, Documents : le fichier est toujours lu
        a = ask(c, he, cid, "Résume ce fichier", **mode)
        assert a["sources"][0]["title"] == "devis" and a["sources"][0]["path"] == "(joint) devis.txt"
        assert "6 800 euros HT" in llm.seen[-1][-1].content
    ask(c, he, cid, "Quel est le délai de maintenance des machines selon ce devis ?")  # fichier + documents de l'entreprise
    sent = llm.seen[-1][-1].content
    assert sent.index("6 800 euros") < sent.index("graisser les axes")  # le fichier joint passe en premier
    assert [f["filename"] for f in c.get(f"/api/v1/conversations/{cid}/files", headers=he).json()] == ["devis.txt"]
    assert db.query(AuditLog).filter_by(action="chat.upload").count() == 1


def test_attached_file_is_private_to_its_conversation_and_author(env, db):
    c, ha, he, llm = env
    cid = conv(c, he); fid = up(c, he, cid).json()["id"]
    other = conv(c, he)
    ask(c, he, other, "devis luminaires LED 6 800 euros")
    assert all("6 800" not in m.content for call in llm.seen for m in call)  # pas dans une autre conversation du même utilisateur
    assert all(h["path"] != "(joint) devis.txt" for h in c.get("/api/v1/search", headers=he, params={"q": "devis luminaires LED"}).json()["hits"])
    assert all(d["path"] != "(joint) devis.txt" for d in c.get("/api/v1/documents", headers=he).json())
    assert all(d["path"] != "(joint) devis.txt" for d in c.get("/api/v1/documents", headers=ha).json())  # ni pour l'admin
    assert c.get(f"/api/v1/documents/{fid}/chunks", headers=ha).status_code == 404
    assert c.get(f"/api/v1/documents/{fid}/chunks", headers=he).status_code == 200  # son auteur peut ouvrir la source
    assert c.get(f"/api/v1/conversations/{cid}/files", headers=ha).status_code == 404  # conversation d'autrui
    assert up(c, ha, cid).status_code == 404
    assert all(s["kind"] != "upload" for s in c.get("/api/v1/data-sources", headers=ha).json())
    src = db.query(DataSource).filter_by(kind="upload").one()
    assert c.post(f"/api/v1/data-sources/{src.id}/index", headers=ha).status_code == 400


def test_delete_file_and_conversation_removes_content(env, db):
    c, ha, he, llm = env
    cid = conv(c, he); f1 = up(c, he, cid).json()["id"]; up(c, he, cid, "b.txt", b"Second fichier de test.")
    assert c.delete(f"/api/v1/conversations/{cid}/files/{f1}", headers=he).status_code == 204
    assert c.delete(f"/api/v1/conversations/{cid}/files/{f1}", headers=he).status_code == 404
    assert [f["filename"] for f in c.get(f"/api/v1/conversations/{cid}/files", headers=he).json()] == ["b.txt"]
    c.delete(f"/api/v1/conversations/{cid}", headers=he)
    assert db.query(Document).filter(Document.path.like("(joint)%")).count() == 0
    assert db.query(DocumentChunk).filter(~DocumentChunk.document_id.in_(db.query(Document.id))).count() == 0


def test_formats_limits_and_errors(env):
    c, ha, he, _ = env
    cid = conv(c, he)
    assert up(c, he, cid, "virus.exe", b"MZ").status_code == 422
    assert up(c, he, cid, "gros.txt", b"x" * (10 * 1024 * 1024 + 1)).json()["detail"].startswith("Fichier trop volumineux")
    assert up(c, he, cid, "vide.txt", b"   ").status_code == 422
    assert up(c, he, cid, "../../etc/passwd.txt", b"nom piege").json()["filename"] == "passwd.txt"  # pas de chemin
    for i in range(9):
        up(c, he, cid, f"f{i}.txt", f"fichier {i}".encode())
    assert "maximum" in up(c, he, cid, "trop.txt", b"un de trop").json()["detail"]
    assert c.post(f"/api/v1/conversations/{cid}/files", headers=he).status_code == 422  # pas de fichier


def test_external_provider_never_receives_attached_file(env):
    c, ha, he, llm = env
    cid = conv(c, he); up(c, he, cid)
    llm.is_external = True
    n = len(llm.seen)
    r = ask(c, he, cid, "Résume ce fichier", use_documents=False)
    assert all("6 800" not in m.content for call in llm.seen[n:] for m in call)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract non installé")
def test_scanned_attachment_is_read_by_ocr(env):
    from test_ocr import scan
    c, ha, he, llm = env
    cid = conv(c, he)
    buf = io.BytesIO(); scan().save(buf, "PDF")
    r = up(c, he, cid, "scan.pdf", buf.getvalue())
    assert r.status_code == 201 and r.json()["ocr"] is True
    ask(c, he, cid, "Résume ce document")
    assert "graisser les axes" in llm.seen[-1][-1].content.lower()
