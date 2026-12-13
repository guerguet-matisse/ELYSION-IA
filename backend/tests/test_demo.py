import subprocess
import sys
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.core.config import Settings, get_settings
from app.demo import COMPTA, DOMAIN, EMAILS, PUBLIC, seed_demo
from app.models import DocumentChunk
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider

T = "Atelier Lumen (démo)"


@pytest.fixture
def demo(client, db):
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40); ov[get_embedder] = lambda: FakeEmbedder()
    llm = FakeLLM("Réponse [1]."); ov[get_provider] = lambda: llm
    r = seed_demo(db, password="Demo-pass-2026", embedder=FakeEmbedder())
    login = lambda who: {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"tenant": T, "email": f"{who}@{DOMAIN}", "password": "Demo-pass-2026"}).json()["access_token"]}
    return client, r, {w: login(w) for w in ("direction", "compta", "employe")}, llm


def paths(c, h):
    return {d["path"] for d in c.get("/api/v1/documents", headers=h).json()}


def test_seed_content_and_embeddings(demo, db):
    c, r, h, _ = demo
    n_chunks = db.query(DocumentChunk).count()
    assert r["embedded"] == n_chunks and n_chunks >= len(PUBLIC) + len(COMPTA) + len(EMAILS) and r["warning"] is None
    assert [u[0] for u in r["users"]] == [f"direction@{DOMAIN}", f"compta@{DOMAIN}", f"employe@{DOMAIN}"]
    with pytest.raises(ValueError):
        seed_demo(db, password="Demo-pass-2026")  # pas de doublon


def test_demo_shows_access_control(demo):
    c, r, h, _ = demo
    emp, cpt, dirc = paths(c, h["employe"]), paths(c, h["compta"]), paths(c, h["direction"])
    assert set(PUBLIC) <= emp and not (set(COMPTA) & emp)  # l'employé ne voit ni la facture ni le budget
    assert set(COMPTA) <= cpt and set(COMPTA) <= dirc
    assert {e["subject"] for e in c.get("/api/v1/emails", headers=h["compta"]).json()} == {"Relance facture F-2026-0917", "RE: Relance facture F-2026-0917"}
    assert len(c.get("/api/v1/emails", headers=h["direction"]).json()) == 3
    assert c.get("/api/v1/emails", headers=h["employe"]).status_code == 403
    q = lambda who, text: [x["path"] for x in c.get("/api/v1/search", headers=h[who], params={"q": text}).json()["hits"]]
    assert "Comptabilite/budget_2026.txt" in q("compta", "budget masse salariale 2026")
    assert "Comptabilite/budget_2026.txt" not in q("employe", "budget masse salariale 2026")


def test_demo_scenarios_work(demo):
    c, r, h, llm = demo
    cid = c.post("/api/v1/conversations", headers=h["employe"]).json()["id"]
    a = c.post(f"/api/v1/conversations/{cid}/messages", headers=h["employe"], json={"content": "Quelle est la procédure de maintenance des machines ?"}).json()
    assert a["sources"][0]["path"] == "Production/procedure_maintenance_machines.txt"
    ids = {d["path"]: d["id"] for d in c.get("/api/v1/documents", headers=h["direction"]).json()}
    cmp = c.post("/api/v1/documents/compare", headers=h["direction"], json={"a": ids["Contrats/Clients/contrat_dupont_2025.txt"],
                                                                          "b": ids["Contrats/Clients/contrat_dupont_2026_avenant.txt"]}).json()
    removed = {b["text"] for b in cmp["blocks"] if b["op"] == "del"}
    assert "Montant annuel : 12 000 euros HT, payable en deux échéances (janvier et juillet)." in removed and cmp["added"] >= 4
    eid = c.get("/api/v1/emails", headers=h["direction"], params={"subject": "Orion"}).json()[0]["id"]
    s = c.post(f"/api/v1/emails/{eid}/summarize", headers=h["direction"]).json()
    assert len(s["used"]) == 3  # toute la conversation e-mail
    d = c.get("/api/v1/dashboard", headers=h["direction"]).json()
    assert d["org"]["users"] == 3 and d["documents"]["files"] == len(PUBLIC) + len(COMPTA)
    src = [x for x in c.get("/api/v1/data-sources", headers=h["direction"]).json()]
    assert c.post(f"/api/v1/data-sources/{src[0]['id']}/index", headers=h["direction"]).json()["status"] == "done"  # « Indexer » fonctionne


def test_cli_seed_demo(tmp_path):
    db = tmp_path / "demo.db"
    env = {"PATH": "/usr/bin:/bin", "ELYSION_SECRET_KEY": "k" * 40, "ELYSION_DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": ".",
           "ELYSION_OLLAMA_URL": "http://127.0.0.1:9", "NO_PROXY": "*"}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True, capture_output=True)
    r = subprocess.run([sys.executable, "-m", "app.cli", "seed-demo"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "direction@atelier-lumen.fr" in r.stdout and "mot de passe commun : Demo-" in r.stdout
    assert "Indexer" in r.stdout  # Ollama absent : création quand même, avec la marche à suivre
