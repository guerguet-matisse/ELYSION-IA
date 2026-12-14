"""v1.6 : partages SMB (vrai serveur SMB2 de test), Exchange sur site (EWS simulé), indexation en arrière-plan."""
import os
import socket
import subprocess
import sys
import time
from datetime import timedelta
from types import SimpleNamespace as NS
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import update
from fakes import FakeEmbedder
from app.api.v1.sources import get_ews_factory, get_smb_client
from app.cli import create_tenant
from app.connectors.exchange import EwsClient
from app.connectors.microsoft365.graph import GraphAuthError, GraphError
from app.core.config import Settings, get_settings
from app.models import DataSource, Document, DocumentChunk, Email, IndexingJob
from app.security.sessions import now
from app.services import jobs
from app.services.ai.embeddings import get_embedder
from test_emails import add_user, login

KEY, PW, V1 = "k" * 40, "S3cret!pass", Fernet.generate_key().decode()
SMB_PW = "password"  # compte du serveur SMB de test


def settings(**kw):
    return Settings(secret_key=KEY, vault_keys=V1, **{"index_background": False, **kw})


@pytest.fixture
def app_(client, db):
    ov = client.app.dependency_overrides
    box = {"s": settings()}
    ov[get_settings] = lambda: box["s"]
    ov[get_embedder] = lambda: FakeEmbedder()
    create_tenant(db, "Acme", "a@acme.fr", PW)
    return NS(c=client, db=db, ov=ov, box=box, h=login(client, "a@acme.fr"))


# ---------------- SMB : vrai serveur SMB2 (impacket) ----------------
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


SERVER = r'''
import sys
from impacket import smbserver
s = smbserver.SimpleSMBServer(listenAddress="127.0.0.1", listenPort=int(sys.argv[2]))
s.addShare("DOCS", sys.argv[1], "partage de test")
s.setSMB2Support(True)
s.addCredential("elysion", 0, "aad3b435b51404eeaad3b435b51404ee", "8846f7eaee8fb117ad06bdd830b7586c")
s.setSMBChallenge("")
s.start()
'''


@pytest.fixture(scope="module")
def smb(tmp_path_factory):
    pytest.importorskip("impacket")
    pytest.importorskip("smbclient")
    root = tmp_path_factory.mktemp("partage")
    (root / "Contrats").mkdir(); (root / ".cache").mkdir(); (root / "Compta" / "2026").mkdir(parents=True)
    (root / "Contrats" / "dupont.txt").write_text("Contrat Dupont : délai d'intervention 48 heures ouvrées.", encoding="utf-8")
    (root / "Compta" / "2026" / "budget.csv").write_text("poste;montant\nCA prévisionnel;2,4 millions", encoding="utf-8")
    (root / ".cache" / "secret.txt").write_text("caché", encoding="utf-8")
    (root / "outil.exe").write_bytes(b"MZ")
    (root / "~$brouillon.txt").write_text("temporaire", encoding="utf-8")
    port = free_port()
    script = root.parent / "srv.py"
    script.write_text(SERVER, encoding="utf-8")
    p = subprocess.Popen([sys.executable, str(script), str(root), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close(); break
        except OSError:
            time.sleep(0.1)
    yield NS(root=root, port=port)
    p.terminate(); p.wait(5)


def smb_payload(port, **kw):
    return {"name": "Serveur de fichiers", "server": "127.0.0.1", "share": "DOCS", "path": "", "username": "elysion",
            "password": SMB_PW, "port": port, "encrypt": False, "acl": ["tenant:*"], **kw}


def test_smb_real_server_index_update_delete(app_, smb):
    c, h = app_.c, app_.h
    t = c.post("/api/v1/data-sources/smb/test", headers=h, json={k: v for k, v in smb_payload(smb.port).items() if k not in ("name", "acl")})
    assert t.status_code == 200 and t.json()["entries"] >= 3, t.text
    bad = c.post("/api/v1/data-sources/smb/test", headers=h, json={**{k: v for k, v in smb_payload(smb.port).items() if k not in ("name", "acl")}, "password": "faux"})
    assert bad.status_code == 400 and "faux" not in bad.text
    assert c.post("/api/v1/data-sources/smb", headers=h, json=smb_payload(smb.port, path="..\\Windows")).status_code == 422
    r = c.post("/api/v1/data-sources/smb", headers=h, json=smb_payload(smb.port))
    assert r.status_code == 201 and SMB_PW not in str(r.json()) and SMB_PW not in str(app_.db.get(DataSource, r.json()["id"]).secret_ref)
    sid = r.json()["id"]
    job = c.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert job["status"] == "done" and job["stats"]["indexed"] == 2, job
    paths = sorted(d.path for d in app_.db.query(Document).filter_by(data_source_id=sid))
    assert paths == ["Compta/2026/budget.csv", "Contrats/dupont.txt"]  # caché, temporaire, exécutable : ignorés
    hits = c.get("/api/v1/search", headers=h, params={"q": "délai intervention Dupont"}).json()["hits"]
    assert hits and hits[0]["title"] == "dupont"
    (smb.root / "Contrats" / "dupont.txt").write_text("Contrat Dupont : délai ramené à 24 heures.", encoding="utf-8")
    (smb.root / "Compta" / "2026" / "budget.csv").unlink()
    job = c.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert job["stats"]["indexed"] == 1 and job["stats"]["deleted"] == 1
    text = " ".join(x.content for x in app_.db.query(DocumentChunk))
    assert "24 heures" in text and "48 heures" not in text
    c.put(f"/api/v1/data-sources/{sid}/secret", headers=h, json={"client_secret": "mauvais-mdp"})
    job = c.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert job["status"] == "failed" and app_.db.query(Document).filter_by(data_source_id=sid).count() == 1  # rien supprimé


class FlakyClient:
    """Client SMB simulé : un sous-dossier illisible ne doit provoquer aucune suppression."""
    def __init__(self, fail): self.fail = fail
    def register_session(self, *a, **k): pass
    def reset_connection_cache(self, **k): pass
    def listdir(self, path, **k): return ["A", "B"]
    def scandir(self, path, **k):
        from datetime import datetime, timezone
        mk = lambda n, d: NS(name=n, smb_info=NS(file_attributes=0x10 if d else 0x20, end_of_file=10, last_write_time=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        if path.endswith("DOCS"):
            return [mk("A", True), mk("B", True)]
        if path.endswith("B") and self.fail:
            raise PermissionError("STATUS_ACCESS_DENIED")
        return [mk("x.txt", False)]
    def open_file(self, path, **k):
        import io
        return io.BytesIO(f"fichier {path[-6:]}".encode())


def test_smb_partial_scan_never_deletes(app_):
    app_.ov[get_smb_client] = lambda: FlakyClient(False)
    sid = app_.c.post("/api/v1/data-sources/smb", headers=app_.h, json=smb_payload(445)).json()["id"]
    assert app_.c.post(f"/api/v1/data-sources/{sid}/index", headers=app_.h).json()["stats"]["indexed"] == 2
    app_.ov[get_smb_client] = lambda: FlakyClient(True)
    job = app_.c.post(f"/api/v1/data-sources/{sid}/index", headers=app_.h).json()
    assert job["stats"]["deletions_skipped"] is True and job["stats"].get("deleted", 0) == 0
    assert app_.db.query(Document).filter_by(data_source_id=sid).count() == 2


# ---------------- Exchange sur site (EWS) ----------------
class Q(list):
    def filter(self, **k):
        since = k["datetime_received__gte"]
        return Q(i for i in self if i.datetime_received >= since)
    def order_by(self, *a): return Q(sorted(self, key=lambda i: i.datetime_received, reverse=True))
    def only(self, *a): return self


class FileAttachment(NS):
    pass


def mail(i, subj, frm, to, body, days, atts=()):
    d = now() - timedelta(days=days)
    return NS(id=f"AAMk{i}", changekey="ck", datetime_received=d, last_modified_time=d, is_draft=False, subject=subj,
              sender=NS(email_address=frm, name="Expéditeur"), to_recipients=[NS(email_address=to, name="")], cc_recipients=None,
              text_body=body, body=body, conversation_id=NS(id=f"conv{i}"), attachments=list(atts), total_count=1)


class FakeAccount:
    def __init__(self, items, sent=()):
        self.items = {i.id: i for i in [*items, *sent]}
        self.inbox, self.sent = Q(items), Q(sent)
        self.inbox.total_count = len(items)
    def fetch(self, ids):
        return [self.items.get(i, Exception("ErrorItemNotFound")) for i, _ in ids]


def ews_payload(**kw):
    return {"name": "Exchange", "url": "https://mail.acme.local/EWS/Exchange.asmx", "username": "ACME\\svc-elysion",
            "password": "Ews-pass-1", "mailboxes": ["alice@acme.fr"], "days": 30, **kw}


def test_ews_indexes_mail_and_attachments_with_mailbox_acl(app_):
    att = FileAttachment(attachment_id=NS(id="att1"), name="devis.txt", content_type="text/plain", size=40, is_inline=False,
                         content="Devis Solaris : 61 euros par panneau.".encode())
    acc = FakeAccount([mail(1, "Proposition Solaris", "solaris@fournisseur.fr", "alice@acme.fr", "Voici notre devis.", 3, [att]),
                       mail(2, "Vieux message", "x@y.fr", "alice@acme.fr", "hors fenêtre", 90)],
                      sent=[mail(3, "RE: Proposition", "alice@acme.fr", "solaris@fournisseur.fr", "Merci, validé.", 1)])
    seen = {}
    def factory(src, pw):
        seen["pw"] = pw
        def account(mb):
            if mb != "alice@acme.fr":
                raise type("ErrorNonExistentMailbox", (Exception,), {})()
            return acc
        return EwsClient(src.config["url"], src.config["username"], pw, account_factory=account)
    app_.ov[get_ews_factory] = lambda: factory
    t = app_.c.post("/api/v1/data-sources/ews/test", headers=app_.h, json={**{k: v for k, v in ews_payload().items() if k not in ("name", "mailboxes", "days")}, "mailbox": "alice@acme.fr"})
    assert t.status_code == 200 and t.json() == {"inbox_total": 2}
    assert app_.c.post("/api/v1/data-sources/ews", headers=app_.h, json=ews_payload(url="http://mail.acme.local/EWS/Exchange.asmx")).status_code == 422  # HTTPS obligatoire
    assert app_.c.post("/api/v1/data-sources/ews", headers=app_.h, json=ews_payload(url="https://outlook.office365.com/EWS/Exchange.asmx")).status_code == 403  # cloud en on-premise
    sid = app_.c.post("/api/v1/data-sources/ews", headers=app_.h, json=ews_payload()).json()["id"]
    job = app_.c.post(f"/api/v1/data-sources/{sid}/index", headers=app_.h).json()
    assert job["status"] == "done" and job["stats"]["indexed"] == 2 and job["stats"]["attachments"] == 1, job
    assert seen["pw"] == "Ews-pass-1"
    e = app_.db.query(Email).filter_by(subject="Proposition Solaris").one()
    assert e.acl == ["mail:alice@acme.fr"] and e.sender == "solaris@fournisseur.fr" and e.thread_id == "conv1"
    att_doc = app_.db.query(Document).filter(Document.title == "devis.txt").one()
    assert att_doc.acl == ["mail:alice@acme.fr"] and "61 euros" in " ".join(x.content for x in att_doc_chunks(app_.db, att_doc))
    add_user(app_.db, "bob@acme.fr", "lecteur", ["emails:read", "docs:read", "chat:use"])
    bob = login(app_.c, "bob@acme.fr")
    assert app_.c.get("/api/v1/search", headers=bob, params={"q": "Solaris devis"}).json()["hits"] == []  # pas sa boîte


def att_doc_chunks(db, d):
    return db.query(DocumentChunk).filter_by(document_id=d.id).all()


def test_ews_errors_map_and_nothing_deleted(app_):
    class Unauth(Exception):
        pass
    Unauth.__name__ = "UnauthorizedError"
    def factory(src, pw):
        def account(mb):
            raise Unauth("401")
        return EwsClient(src.config["url"], src.config["username"], pw, account_factory=account)
    app_.ov[get_ews_factory] = lambda: factory
    sid = app_.c.post("/api/v1/data-sources/ews", headers=app_.h, json=ews_payload()).json()["id"]
    job = app_.c.post(f"/api/v1/data-sources/{sid}/index", headers=app_.h).json()
    assert job["status"] == "failed" and "refusés" in job["error"]
    cl = EwsClient("https://x/EWS/Exchange.asmx", "u", "p", account_factory=lambda mb: FakeAccount([]))
    with pytest.raises(GraphError):
        cl.get_message("a@b.fr", "inconnu")
    assert isinstance(cl._wrap(Unauth("x")), GraphAuthError)


# ---------------- indexation en arrière-plan ----------------
@pytest.fixture
def folder(app_, tmp_path):
    for i in range(6):
        (tmp_path / f"note{i}.txt").write_text(f"Note numéro {i} sur la maintenance des machines.", encoding="utf-8")
    app_.box["s"] = settings(fs_allowed_roots=[str(tmp_path)], index_background=True, index_commit_every=2)
    sid = app_.c.post("/api/v1/data-sources", headers=app_.h, json={"name": "Notes", "kind": "filesystem", "root": str(tmp_path),
                                                                   "acl": ["tenant:*"]}).json()["id"]
    return NS(sid=sid, path=tmp_path)


def test_background_queue_progress_and_single_job(app_, folder, monkeypatch):
    woke = []
    monkeypatch.setattr(jobs.runner, "wake", lambda: woke.append(1))
    r = app_.c.post(f"/api/v1/data-sources/{folder.sid}/index", headers=app_.h)
    assert r.status_code == 202 and r.json()["status"] == "queued" and woke
    r2 = app_.c.post(f"/api/v1/data-sources/{folder.sid}/index", headers=app_.h)
    assert r2.json()["id"] == r.json()["id"]  # une seule tâche par source
    commits = []
    real = jobs.progress_hook
    def spy(db, job, every):
        tick = real(db, job, every)
        def t(stats):
            tick(stats); commits.append(dict(job.stats or {}))
        return t
    monkeypatch.setattr(jobs, "progress_hook", spy)
    done = jobs.run_pending(app_.db, app_.box["s"], jobs.Deps(embedder=FakeEmbedder()))
    assert [j.status for j in done] == ["done"] and done[0].stats["indexed"] == 6 and "in_progress" not in done[0].stats
    assert any(c.get("in_progress") for c in commits)  # progression enregistrée en cours de route
    lst = app_.c.get("/api/v1/indexing-jobs", headers=app_.h).json()
    assert lst[0]["status"] == "done" and lst[0]["trigger"] == "manual"


def test_cancel_running_job_keeps_existing_documents(app_, folder, monkeypatch):
    app_.box["s"] = settings(fs_allowed_roots=[str(folder.path)], index_background=False)
    app_.c.post(f"/api/v1/data-sources/{folder.sid}/index", headers=app_.h)
    assert app_.db.query(Document).count() == 6
    for i in range(6):
        (folder.path / f"note{i}.txt").write_text(f"Nouvelle version {i}", encoding="utf-8")
    (folder.path / "note5.txt").unlink()
    app_.box["s"] = settings(fs_allowed_roots=[str(folder.path)], index_background=True, index_commit_every=2)
    monkeypatch.setattr(jobs.runner, "wake", lambda: None)
    jid = app_.c.post(f"/api/v1/data-sources/{folder.sid}/index", headers=app_.h).json()["id"]
    import app.services.documents.indexer as ix
    real, n = ix.extract_text, [0]
    def slow(p):
        n[0] += 1
        if n[0] == 1:  # l'administrateur annule pendant l'indexation
            assert app_.c.post(f"/api/v1/indexing-jobs/{jid}/cancel", headers=app_.h).json()["status"] == "cancelling"
        return real(p)
    monkeypatch.setattr(ix, "extract_text", slow)
    j = jobs.run_pending(app_.db, app_.box["s"], jobs.Deps())[0]
    assert j.status == "cancelled" and "rien n'a été supprimé" in j.error
    assert app_.db.query(Document).filter_by(data_source_id=folder.sid).count() == 6  # note5 encore là : aucune suppression
    assert app_.c.post(f"/api/v1/indexing-jobs/{jid}/cancel", headers=app_.h).status_code == 400


def test_cancel_queued_recover_and_schedule(app_, folder, monkeypatch):
    monkeypatch.setattr(jobs.runner, "wake", lambda: None)
    jid = app_.c.post(f"/api/v1/data-sources/{folder.sid}/index", headers=app_.h).json()["id"]
    assert app_.c.post(f"/api/v1/indexing-jobs/{jid}/cancel", headers=app_.h).json()["status"] == "cancelled"
    assert jobs.run_pending(app_.db, app_.box["s"], jobs.Deps()) == []
    j, _ = jobs.enqueue(app_.db, app_.db.get(DataSource, folder.sid))
    j.status = "running"; app_.db.commit()  # serveur arrêté en pleine indexation
    assert jobs.recover(app_.db) == 1 and app_.db.get(IndexingJob, j.id).status == "queued"
    assert jobs.run_pending(app_.db, app_.box["s"], jobs.Deps())[0].status == "done"
    assert app_.c.put(f"/api/v1/data-sources/{folder.sid}/schedule", headers=app_.h, json={"hours": 200}).status_code == 422
    assert app_.c.put(f"/api/v1/data-sources/{folder.sid}/schedule", headers=app_.h, json={"hours": 6}).json()["config"]["schedule_hours"] == 6
    assert jobs.schedule_due(app_.db) == 0  # dernière indexation récente
    app_.db.execute(update(IndexingJob).values(finished_at=now() - timedelta(hours=7), created_at=now() - timedelta(hours=7))); app_.db.commit()
    assert jobs.schedule_due(app_.db) == 1 and jobs.schedule_due(app_.db) == 0  # pas de doublon
    q = app_.db.query(IndexingJob).filter_by(status="queued").one()
    assert q.trigger == "schedule"


def test_runner_thread_processes_queue(app_, folder, monkeypatch):
    """Le vrai fil de travail traite la file. Le test attend sans toucher la base pendant que le fil travaille."""
    import threading
    from app.database import session as dbs
    jid = jobs.enqueue(app_.db, app_.db.get(DataSource, folder.sid))[0].id
    monkeypatch.setattr(dbs, "_Session", lambda: _Shared(app_.db))
    monkeypatch.setattr(jobs, "default_deps", lambda s: jobs.Deps())
    done, real = threading.Event(), jobs.run_pending
    def spy(*a, **k):
        r = real(*a, **k)
        if r:
            done.set()
        return r
    monkeypatch.setattr(jobs, "run_pending", spy)
    jobs.runner.start(app_.box["s"])
    try:
        assert done.wait(10)
    finally:
        jobs.runner.stop()
        jobs.runner._thread.join(5)
    app_.db.expire_all()
    j = app_.db.get(IndexingJob, jid)
    assert j.status == "done", j.error


class _Shared:
    def __init__(self, s): self.s = s
    def __enter__(self): return self.s
    def __exit__(self, *a): return False
