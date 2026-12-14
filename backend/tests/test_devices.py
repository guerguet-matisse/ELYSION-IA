import threading
import time
from datetime import timedelta
import pytest
from fakes import FakeLLM
from app.models import AuditLog, Device, Message
from app.security.sessions import now
from app.services.agent.hub import AgentHub, hub
from app.services.ai.registry import get_provider
from test_demo import demo  # noqa: F401

DOC = "Note perso : le code du cadenas du local vélo est 4812. Rendez-vous chez le dentiste jeudi."


def pair(c, h, name="PC-Lea"):
    code = c.post("/api/v1/devices/pairing", headers=h, json={"name": name}).json()["code"]
    r = c.post("/api/v1/agent/pair", json={"code": code.lower(), "name": "LAPTOP-123", "os": "windows"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Device " + r.json()["token"]}, r.json()["device_id"], code


class Agent(threading.Thread):
    """Agent simulé : interroge le serveur, répond avec des passages de « son » disque."""
    def __init__(self, c, auth, results):
        super().__init__(daemon=True)
        self.c, self.auth, self.results, self.got, self.stop = c, auth, results, [], False

    def run(self):
        while not self.stop:
            r = self.c.get("/api/v1/agent/poll?wait=2", headers=self.auth)
            if r.status_code != 200:
                return
            for q in r.json()["requests"]:
                self.got.append(q)
                self.c.post(f"/api/v1/agent/results/{q['id']}", headers=self.auth, json={"results": self.results})


def test_pairing_code_single_use_and_expiry(demo, db):
    c, _, h, _ = demo
    auth, did, code = pair(c, h["employe"])
    assert c.post("/api/v1/agent/pair", json={"code": code, "name": "Autre"}).status_code == 400  # usage unique
    d = db.get(Device, did)
    assert d.token_hash and d.pair_code_hash is None and d.name == "PC-Lea" and d.os == "windows"
    code2 = c.post("/api/v1/devices/pairing", headers=h["employe"], json={}).json()["code"]
    db.query(Device).filter(Device.pair_code_hash.is_not(None)).update({"pair_expires_at": now() - timedelta(seconds=1)}); db.commit()
    assert c.post("/api/v1/agent/pair", json={"code": code2, "name": "X"}).status_code == 400  # expiré
    assert c.post("/api/v1/agent/pair", json={"code": "ZZZZ-ZZZZ", "name": "X"}).status_code == 400
    assert c.get("/api/v1/agent/poll?wait=1", headers={"Authorization": "Device faux"}).status_code == 401
    assert c.get("/api/v1/agent/poll?wait=1", headers={"Authorization": "Bearer " + "x"}).status_code == 401
    assert [x["name"] for x in c.get("/api/v1/devices", headers=h["employe"]).json()] == ["PC-Lea"]
    assert c.get("/api/v1/devices", headers=h["compta"]).json() == []  # chacun ne voit que ses PC


def test_local_files_answer_only_for_owner_and_never_stored(demo, db):
    c, _, h, llm = demo
    llm.answer = "Le code du cadenas est 4812 [1]."
    with c:
        auth, did, _ = pair(c, h["employe"])
        a = Agent(c, auth, [{"path": "Documents/notes.txt", "title": "notes.txt", "excerpt": DOC, "score": 3.2}])
        a.start()
        try:
            _scenario(c, h, db, llm, a, auth, did)
        finally:  # un échec ne doit jamais laisser l'agent simulé tourner (blocage du test)
            a.stop = True
            a.join(5)


def _scenario(c, h, db, llm, a, auth, did):
    if True:
        for _ in range(50):
            if hub.online(did):
                break
            time.sleep(0.05)
        assert c.get("/api/v1/devices/status", headers=h["employe"]).json() == {"online": 1}
        cid = c.post("/api/v1/conversations", headers=h["employe"]).json()["id"]
        m = c.post(f"/api/v1/conversations/{cid}/messages", headers=h["employe"], json={"content": "code du cadenas du local vélo ?"}).json()
        assert a.got and a.got[0]["q"] == "code du cadenas du local vélo ?"
        s = m["sources"][0]
        assert s["kind"] == "local" and s["title"] == "notes.txt" and s["device"] == "PC-Lea" and s["excerpt"] == "" and s["cited"]
        assert "4812" in llm.seen[-1][-1].content  # le modèle a lu le passage…
        stored = " ".join(str(x.sources) for x in db.query(Message).all())
        assert "dentiste" not in stored  # …mais il n'est pas conservé
        log = db.query(AuditLog).filter_by(action="local.search").one().detail
        assert log == {"devices": 1, "answered": 1, "results": 1, "used": 1}
        # un autre utilisateur : sa question n'atteint jamais ce PC
        n = len(a.got)
        cid2 = c.post("/api/v1/conversations", headers=h["compta"]).json()["id"]
        c.post(f"/api/v1/conversations/{cid2}/messages", headers=h["compta"], json={"content": "code du cadenas du local vélo ?"})
        assert len(a.got) == n
        # désactivé par l'utilisateur, ou fournisseur externe : rien n'est demandé au PC
        c.post(f"/api/v1/conversations/{cid}/messages", headers=h["employe"], json={"content": "code du cadenas ?", "local": False})
        llm.is_external = True
        c.post(f"/api/v1/conversations/{cid}/messages", headers=h["employe"], json={"content": "code du cadenas ?"})
        assert len(a.got) == n
        llm.is_external = False
        # retrait par l'administrateur : l'agent est déconnecté, sans accès au contenu
        lst = c.get("/api/v1/admin/devices", headers=h["direction"]).json()
        assert [(x["name"], x["owner"]) for x in lst] == [("PC-Lea", "employe@atelier-lumen.fr")]
        assert c.get("/api/v1/admin/devices", headers=h["employe"]).status_code == 403
        assert c.delete(f"/api/v1/devices/{did}", headers=h["compta"]).status_code == 404  # pas le sien
        assert c.delete(f"/api/v1/admin/devices/{did}", headers=h["direction"]).status_code == 204
        assert c.get("/api/v1/agent/poll?wait=1", headers=auth).status_code == 401


def test_offline_or_slow_device_does_not_block(demo, db):
    c, _, h, llm = demo
    with c:
        auth, did, _ = pair(c, h["employe"])
        cid = c.post("/api/v1/conversations", headers=h["employe"]).json()["id"]
        t0 = time.monotonic()
        c.post(f"/api/v1/conversations/{cid}/messages", headers=h["employe"], json={"content": "budget Orion ?"})
        assert time.monotonic() - t0 < 2  # PC jamais connecté : pas d'attente
        assert db.query(AuditLog).filter_by(action="local.search").count() == 0


def test_results_validation_and_stats(demo, db):
    c, _, h, _ = demo
    auth, did, _ = pair(c, h["employe"])
    assert c.post("/api/v1/agent/results/inconnu", headers=auth, json={"results": []}).status_code == 404
    big = [{"path": "a", "title": "a", "excerpt": "x"}] * 11
    assert c.post("/api/v1/agent/results/x", headers=auth, json={"results": big}).status_code == 422
    assert c.post("/api/v1/agent/stats", headers=auth, json={"files": 120, "chunks": 900, "folders": 3, "version": "1.5"}).status_code == 204
    assert db.get(Device, did).stats["files"] == 120


def test_hub_routes_answers_to_the_right_device():
    import asyncio
    h = AgentHub()
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True); th.start()
    polled = asyncio.run_coroutine_threadsafe(h.poll("pc-a", 3), loop)
    time.sleep(0.1)
    res: dict = {}
    asker = threading.Thread(target=lambda: res.update(h.ask(["pc-a"], "q", 5, 2)))
    asker.start()
    reqs = polled.result(3)
    assert len(reqs) == 1 and reqs[0]["q"] == "q"
    assert not h.deliver("pc-b", reqs[0]["id"], [{"x": 1}])  # un autre appareil ne peut pas répondre
    assert h.deliver("pc-a", reqs[0]["id"], [{"x": 1}])
    asker.join(3)
    assert res == {"pc-a": [{"x": 1}]}
    assert not h.deliver("pc-a", reqs[0]["id"], [])  # demande close
    # agent redémarré : l'ancienne attente (connexion morte) ne capte jamais la demande
    stale = asyncio.run_coroutine_threadsafe(h.poll("pc-a", 5), loop)
    time.sleep(0.1)
    fresh = asyncio.run_coroutine_threadsafe(h.poll("pc-a", 5), loop)
    assert stale.result(2) == []  # libérée dès l'arrivée de la nouvelle
    res.clear()
    asker = threading.Thread(target=lambda: res.update(h.ask(["pc-a"], "q2", 5, 2)))
    asker.start()
    got = fresh.result(3)
    assert [r["q"] for r in got] == ["q2"]
    h.deliver("pc-a", got[0]["id"], [{"y": 2}])
    asker.join(3)
    assert res == {"pc-a": [{"y": 2}]}
    # demande déposée sans attente en cours : remise à la prochaine connexion (si toujours valable)
    asker = threading.Thread(target=lambda: res.update(h.ask(["pc-a"], "q3", 5, 2)))
    asker.start(); time.sleep(0.2)
    later = asyncio.run_coroutine_threadsafe(h.poll("pc-a", 5), loop).result(2)
    assert [r["q"] for r in later] == ["q3"]
    h.deliver("pc-a", later[0]["id"], [])
    asker.join(3)
    loop.call_soon_threadsafe(loop.stop)


def test_max_devices(demo):
    c, _, h, _ = demo
    for i in range(5):
        pair(c, h["compta"], f"PC{i}")
    assert c.post("/api/v1/devices/pairing", headers=h["compta"], json={}).status_code == 400


def test_pairing_shows_server_certificate_fingerprint(tmp_path):
    """L'empreinte affichée dans ELYSION est calculée comme dans l'agent (SHA-256 du certificat DER)."""
    import hashlib, importlib.util, pathlib
    from app.api.v1.devices import cert_fingerprint
    from app.core.config import Settings
    root = pathlib.Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("mk", root / "infrastructure/scripts/make_cert.py")
    mk = importlib.util.module_from_spec(spec); spec.loader.exec_module(mk)
    crt, _ = mk.make_cert(tmp_path, ["localhost"], ["127.0.0.1"])
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    der = x509.load_pem_x509_certificate(crt.read_bytes()).public_bytes(Encoding.DER)
    assert cert_fingerprint(Settings(secret_key="k" * 40, tls_cert_file=str(crt))) == hashlib.sha256(der).hexdigest().upper()
    assert cert_fingerprint(Settings(secret_key="k" * 40, tls_cert_file=str(tmp_path / "absent.crt"))) is None
    assert cert_fingerprint(Settings(secret_key="k" * 40, tls_cert_file=str(tmp_path))) is None  # dossier (montage Docker sans fichier)
