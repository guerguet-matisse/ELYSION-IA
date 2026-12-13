from types import SimpleNamespace as NS
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider
from app.services.search.rerank import FastEmbedReranker, RerankError, get_reranker, rerank
from app.services.search.retrieval import Hit


class KeywordReranker:
    """Faux cross-encoder : favorise les passages contenant le mot « échéance »."""
    name = "fake"

    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def scores(self, query, passages):
        self.calls.append((query, passages))
        if self.fail:
            raise RerankError("modèle absent")
        return [5.0 if "échéance" in p else (1.0 if "contrat" in p.lower() else -3.0) for p in passages]


def H(i, doc, text):
    return Hit(f"c{i}", doc, i, text, score=1.0 / (i + 1))


def test_rerank_orders_filters_and_diversifies():
    hits = [H(0, "a", "Contrat cadre"), H(1, "a", "Contrat annexe"), H(2, "b", "Recette de cuisine"), H(3, "c", "Date d'échéance du contrat"),
            H(4, "c", "Autre échéance")]
    out, done = rerank(KeywordReranker(), "échéance du contrat", hits, top_k=3)
    assert done and [h.chunk_id for h in out] == ["c3", "c4", "c0"] and out[0].rerank == 5.0
    out, _ = rerank(KeywordReranker(), "q", hits, top_k=10, min_score=0)
    assert "c2" not in [h.chunk_id for h in out]  # seuil de pertinence : le hors-sujet disparaît
    out, _ = rerank(KeywordReranker(), "q", hits, top_k=10, per_doc=1)
    assert len({h.document_id for h in out}) == len(out)


def test_rerank_failure_keeps_original_order():
    hits = [H(i, "d", f"t{i}") for i in range(5)]
    out, done = rerank(KeywordReranker(fail=True), "q", hits, top_k=3)
    assert not done and [h.chunk_id for h in out] == ["c0", "c1", "c2"]
    assert rerank(None, "q", hits, 2) == (hits[:2], False)


def test_real_fastembed_unavailable_offline_raises_clean_error(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")  # serveur sans Internet (installation sur site isolée)
    r = FastEmbedReranker("BAAI/bge-reranker-v2-m3-int8", str(tmp_path))
    assert r.scores("q", []) == []
    with pytest.raises(RerankError):  # téléchargement impossible ici : erreur propre, jamais de plantage
        r.scores("q", ["passage"])


def test_get_reranker_config():
    assert get_reranker(Settings(secret_key="k" * 40, reranker="none")) is None
    a = get_reranker(Settings(secret_key="k" * 40))
    assert isinstance(a, FastEmbedReranker) and a is get_reranker(Settings(secret_key="k" * 40))  # instance partagée


@pytest.fixture
def env(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    (root / "contrat.txt").write_text("Contrat de maintenance avec la société Dupont pour les machines.", encoding="utf-8")
    (root / "echeance.txt").write_text("Le contrat Dupont arrive à échéance le 31 mars 2026.", encoding="utf-8")
    (root / "cuisine.txt").write_text("Recette : contrat de la tarte, Dupont aime les pommes.", encoding="utf-8")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)], rag_top_k=2)
    ov[get_embedder] = lambda: FakeEmbedder(); ov[get_provider] = lambda: FakeLLM("ok [1]")
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    h = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "a@acme.fr", "password": "S3cret!pass"}).json()["access_token"]}
    sid = client.post("/api/v1/data-sources", headers=h, json={"name": "S", "root": str(root)}).json()["id"]
    client.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    return client, h


def test_search_and_chat_use_reranker(env):
    c, h = env
    rr = KeywordReranker()
    c.app.dependency_overrides[get_reranker] = lambda: rr
    hits = c.get("/api/v1/search", headers=h, params={"q": "contrat Dupont", "limit": 3}).json()["hits"]
    assert hits[0]["path"] == "echeance.txt" and hits[0]["rerank"] == 5.0 and len(rr.calls[-1][1]) == 3  # tous les candidats relus
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    r = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "quand finit le contrat Dupont ?"}).json()
    assert r["sources"][0]["path"] == "echeance.txt" and len(r["sources"]) <= 2  # rag_top_k respecté après reranking
    c.app.dependency_overrides[get_reranker] = lambda: KeywordReranker(fail=True)
    assert c.get("/api/v1/search", headers=h, params={"q": "contrat Dupont"}).status_code == 200  # modèle en panne : recherche intacte
