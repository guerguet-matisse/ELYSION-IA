import shutil
import docx, openpyxl
from pptx import Presentation
import pytest
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import Document, DocumentChunk, Permission, Role, User
from app.security.auth import hash_password
from app.services.ai.embeddings import get_embedder
from fakes import FakeEmbedder
from app.services.documents.chunk import chunk_text
from app.services.documents.extract import ExtractionError, extract_text

KEY = "k" * 40


def make_pdf(path, text):
    stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % x
    path.write_bytes(out)


@pytest.fixture
def files(tmp_path):
    r = tmp_path / "data"; (r / "sub").mkdir(parents=True)
    (r / "note.txt").write_text("Contrat Dupont signé en 2025.\nClause de confidentialité.", encoding="utf-8")
    (r / "t.csv").write_text("nom;montant\nDupont;1200\n", encoding="utf-8")
    d = docx.Document(); d.add_paragraph("Procédure de maintenance des machines."); d.save(r / "sub" / "proc.docx")
    wb = openpyxl.Workbook(); wb.active.append(["Facture", "Septembre", 450]); wb.save(r / "f.xlsx")
    p = Presentation(); s = p.slides.add_slide(p.slide_layouts[5]); s.shapes.title.text = "Devis fournisseur"; p.save(r / "d.pptx")
    make_pdf(r / "doc.pdf", "Rapport annuel 2025")
    (r / "casse.pdf").write_bytes(b"pas un pdf")
    (r / "image.svg").write_bytes(b"<svg/>")
    return r


@pytest.fixture
def env(client, db, files, tmp_path):
    client.app.dependency_overrides[get_settings] = lambda: Settings(secret_key=KEY, fs_allowed_roots=[str(tmp_path)])
    client.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    return client


def tok(c, tenant, email, pw="S3cret!pass"):
    t = c.post("/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": pw}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def add_user(db, tenant_name, email, role, perms=()):
    from app.models import Tenant
    t = db.query(Tenant).filter_by(name=tenant_name).one()
    r = Role(tenant_id=t.id, name=role); db.add(r); db.flush()
    for p in perms: db.add(Permission(role_id=r.id, code=p))
    u = User(tenant_id=t.id, email=email, password_hash=hash_password("S3cret!pass"), roles=[r])
    db.add(u); db.commit(); return u


def mk_source(c, h, files, **kw):
    return c.post("/api/v1/data-sources", headers=h, json={"name": "Partage", "root": str(files), **kw})


def test_extractors(files):
    assert "Dupont" in extract_text(files / "note.txt")
    assert "Dupont | 1200" in extract_text(files / "t.csv")
    assert "maintenance" in extract_text(files / "sub" / "proc.docx")
    assert "Facture | Septembre | 450" in extract_text(files / "f.xlsx")
    assert "Devis fournisseur" in extract_text(files / "d.pptx")
    assert "Rapport annuel" in extract_text(files / "doc.pdf")
    with pytest.raises(ExtractionError):
        extract_text(files / "casse.pdf")


def test_chunking():
    assert chunk_text("") == []
    c = chunk_text("\n".join(f"ligne {i} " + "x" * 80 for i in range(50)), max_chars=500)
    assert len(c) > 5 and all(len(x) <= 500 for x in c)
    big = chunk_text("a" * 2500, max_chars=1000, overlap=100)
    assert all(len(x) <= 1000 for x in big) and len(big) == 3


def test_index_flow(env, db, files):
    h = tok(env, "Acme", "a@acme.fr")
    sid = mk_source(env, h, files).json()["id"]
    j = env.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert j["status"] == "done"
    assert {k: j["stats"][k] for k in ("scanned", "indexed", "unchanged", "errors", "deleted")} == \
        {"scanned": 7, "indexed": 6, "unchanged": 0, "errors": 1, "deleted": 0}
    assert j["stats"]["embedded"] == 6 and j["stats"]["embed_pending"] == 0
    docs = env.get("/api/v1/documents", headers=h).json()
    assert {d["path"]: d["index_state"] for d in docs}["casse.pdf"] == "error"
    assert "image.svg" not in {d["path"] for d in docs}
    # 2e passage : rien ne change
    j2 = env.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert j2["stats"]["unchanged"] == 6 and j2["stats"]["indexed"] == 0
    # modification + suppression
    (files / "note.txt").write_text("Nouveau contenu", encoding="utf-8")
    (files / "f.xlsx").unlink()
    j3 = env.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert j3["stats"]["indexed"] == 1 and j3["stats"]["deleted"] == 1
    n = db.query(Document).filter_by(path="note.txt").one()
    assert [c.content for c in db.query(DocumentChunk).filter_by(document_id=n.id)] == ["Nouveau contenu"]
    assert db.query(Document).filter_by(path="f.xlsx").count() == 0
    assert db.query(DocumentChunk).filter(~DocumentChunk.document_id.in_(db.query(Document.id))).count() == 0


def test_source_unavailable_keeps_index(env, db, files):
    h = tok(env, "Acme", "a@acme.fr")
    sid = mk_source(env, h, files).json()["id"]
    env.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    before = db.query(Document).count()
    shutil.rmtree(files)
    j = env.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert j["status"] == "failed" and db.query(Document).count() == before


def test_root_must_be_allowed(env, files):
    h = tok(env, "Acme", "a@acme.fr")
    assert env.post("/api/v1/data-sources", headers=h, json={"name": "x", "root": "/etc"}).status_code == 400
    assert env.post("/api/v1/data-sources", headers=h,
                    json={"name": "x", "root": str(files / ".." / ".." / "etc")}).status_code == 400
    assert env.post("/api/v1/data-sources", headers=h,
                    json={"name": "x", "root": str(files), "kind": "smb"}).status_code == 400


def test_acl_enforced(env, db, files):
    h = tok(env, "Acme", "a@acme.fr")
    sid = mk_source(env, h, files, acl=["role:compta"]).json()["id"]
    env.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    add_user(db, "Acme", "c@acme.fr", "compta", ["docs:read"]); add_user(db, "Acme", "e@acme.fr", "employe", ["docs:read"])
    hc, he = tok(env, "Acme", "c@acme.fr"), tok(env, "Acme", "e@acme.fr")
    assert len(env.get("/api/v1/documents", headers=hc).json()) == 7
    assert env.get("/api/v1/documents", headers=he).json() == []
    assert env.get("/api/v1/documents", headers=h).json() == []  # même admin : pas de contournement
    did = env.get("/api/v1/documents", headers=hc).json()[0]["id"]
    assert env.get(f"/api/v1/documents/{did}", headers=he).status_code == 404
    # changement de permissions : resynchronisé au passage suivant
    db.query(Document).count()
    from app.models import DataSource
    s = db.get(DataSource, sid); s.config = {**s.config, "acl": ["tenant:*"]}; db.commit()
    env.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    assert len(env.get("/api/v1/documents", headers=he).json()) == 7


def test_empty_acl_denies(env, db, files):
    h = tok(env, "Acme", "a@acme.fr")
    sid = mk_source(env, h, files, acl=[]).json()["id"]
    env.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    assert env.get("/api/v1/documents", headers=h).json() == []


def test_admin_only_and_tenant_isolation(env, db, files):
    h = tok(env, "Acme", "a@acme.fr")
    sid = mk_source(env, h, files).json()["id"]
    add_user(db, "Acme", "e@acme.fr", "employe", ["docs:read"])
    he = tok(env, "Acme", "e@acme.fr")
    assert env.post("/api/v1/data-sources", headers=he, json={"name": "x", "root": str(files)}).status_code == 403
    assert env.post(f"/api/v1/data-sources/{sid}/index", headers=he).status_code == 403
    assert env.get("/api/v1/data-sources").status_code == 401
    create_tenant(db, "Autre", "o@o.fr", "S3cret!pass")
    ho = tok(env, "Autre", "o@o.fr")
    assert env.post(f"/api/v1/data-sources/{sid}/index", headers=ho).status_code == 404
    assert env.get("/api/v1/data-sources", headers=ho).json() == []


@pytest.mark.skipif(not __import__("os").path.isdir("/proc/self/fd"), reason="Linux uniquement")
@pytest.mark.parametrize("name", ["note.txt", "t.csv", "sub/proc.docx", "f.xlsx", "d.pptx", "doc.pdf"])
def test_extractors_release_file_handles(files, name):
    import os
    extract_text(files / name)
    held = [os.readlink(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd") if os.path.exists(f"/proc/self/fd/{fd}")]
    assert str(files / name) not in held


def test_me_permissions_and_chunks_acl_audit(env, db, files):
    from app.models import AuditLog
    h = tok(env, "Acme", "a@acme.fr")
    assert "admin:*" in env.get("/api/v1/auth/me", headers=h).json()["permissions"]
    sid = mk_source(env, h, files).json()["id"]
    env.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    d = next(x for x in env.get("/api/v1/documents", headers=h).json() if x["path"] == "note.txt")
    ch = env.get(f"/api/v1/documents/{d['id']}/chunks", headers=h).json()
    assert ch[0]["position"] == 0 and "Dupont" in ch[0]["content"]
    assert db.query(AuditLog).filter_by(action="document.read").count() == 1
    add_user(db, "Acme", "e@acme.fr", "employe", ["docs:read"])
    he = tok(env, "Acme", "e@acme.fr")
    assert env.get(f"/api/v1/documents/{d['id']}/chunks", headers=he).status_code == 404
    assert env.get("/api/v1/auth/me", headers=he).json()["permissions"] == ["docs:read"]
