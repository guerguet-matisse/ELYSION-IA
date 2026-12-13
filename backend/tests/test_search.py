import httpx
import pytest
from fakes import FakeEmbedder, FakeLLM
from sqlalchemy.dialects import postgresql
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, DataSource, Document, DocumentChunk, Permission, Role, User
from app.security.auth import hash_password
from app.services.ai.base import AIError
from app.services.ai.embeddings import OllamaEmbedder, OpenAICompatEmbedder, build_embedder, get_embedder
from app.services.ai.registry import get_provider
from app.services.rag.answer import NO_RESULT, SYSTEM_RAG
from app.services.search.retrieval import Hit, PgRetriever, fuse
from app.services.search.text import tokenize

KEY = "k" * 40
DOCS = {"contrat_dupont.txt": "Contrat Dupont signé en 2025. Clause de confidentialité et durée de 3 ans.",
        "procedure.txt": "Procédure de maintenance des machines : graisser les axes chaque mois.",
        "facture.txt": "Facture de septembre : montant 450 euros, fournisseur Martin."}


@pytest.fixture
def env(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    for n, t in DOCS.items():
        (root / n).write_text(t, encoding="utf-8")
    emb, llm = FakeEmbedder(), FakeLLM("Le contrat est signé [1].")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key=KEY, fs_allowed_roots=[str(tmp_path)])
    ov[get_embedder] = lambda: emb
    ov[get_provider] = lambda: llm
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    client.root, client.emb, client.llm = root, emb, llm
    return client


def tok(c, email="a@acme.fr", tenant="Acme"):
    t = c.post("/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": "S3cret!pass"}).json()
    return {"Authorization": f"Bearer {t['access_token']}"}


def index(c, h, **kw):
    sid = c.post("/api/v1/data-sources", headers=h, json={"name": "P", "root": str(c.root), **kw}).json()["id"]
    return sid, c.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()


def new_conv(c, h):
    return c.post("/api/v1/conversations", headers=h).json()["id"]


def ask(c, h, q, **kw):
    return c.post(f"/api/v1/conversations/{new_conv(c, h)}/messages", headers=h, json={"content": q, **kw})


def add_user(db, email, role, perms=()):
    t = db.query(Role).first().tenant_id
    r = Role(tenant_id=t, name=role); db.add(r); db.flush()
    for p in perms: db.add(Permission(role_id=r.id, code=p))
    db.add(User(tenant_id=t, email=email, password_hash=hash_password("S3cret!pass"), roles=[r])); db.commit()


def test_tokenize():
    assert tokenize("Retrouve le contrat de Dupont signé en 2025") == ["contrat", "dupont", "signe", "2025"]
    assert "signé" in tokenize("signé", accents=True)


def test_fuse_rrf_gate_and_diversity():
    v = [Hit("a", "d1", 0, "x", cos=0.9), Hit("b", "d1", 1, "x", cos=0.8), Hit("c", "d1", 2, "x", cos=0.7),
         Hit("z", "d2", 0, "x", cos=0.1)]
    l = [Hit("b", "d1", 1, "x", lex=1.0), Hit("q", "d3", 0, "x", lex=0.5)]
    out = fuse(v, l, min_cos=0.45, top_k=10, per_doc=2)
    ids = [h.chunk_id for h in out]
    assert ids[0] == "b" and "z" not in ids  # b cumule les deux listes ; z sous le seuil
    assert sum(h.document_id == "d1" for h in out) == 2  # diversité
    assert "q" in ids  # accepté par le lexical seul


def test_embedders():
    ok = lambda r: httpx.Response(200, json={"embeddings": [[0.1] * 1024]})
    assert len(OllamaEmbedder("http://x", "m", transport=httpx.MockTransport(ok)).embed(["a"])[0]) == 1024
    bad = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[0.1] * 3]}))
    with pytest.raises(AIError):
        OllamaEmbedder("http://x", "m", transport=bad).embed(["a"])
    oa = httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 1024}]}))
    assert OpenAICompatEmbedder("http://x/v1", "k", "m", transport=oa).embed(["a"])[0][0] == 0.1
    with pytest.raises(AIError):
        build_embedder(Settings(secret_key=KEY, embedding_provider="openai_compat", openai_base_url="http://x",
                                openai_embed_model="m"))


def test_pg_sql_shape():
    d = postgresql.dialect()
    v = str(PgRetriever.vector_stmt("t", ["d"], [0.1] * 1024).compile(dialect=d))
    l = str(PgRetriever.lexical_stmt("t", ["d"], ["contrat", "dupont"]).compile(dialect=d))
    assert "<=>" in v and "ORDER BY" in v and "tenant_id" in v and "document_id IN" in v
    assert "to_tsvector" in l and "elysion_unaccent" in l and "@@" in l and "ts_rank_cd" in l and "tenant_id" in l


def test_index_embeds_and_resumes(env, db):
    h = tok(env)
    env.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(fail=True)
    sid, j = index(env, h)
    assert j["stats"]["embedded"] == 0 and j["stats"]["embed_pending"] == 3 and "incomplets" in j["error"]
    env.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    j2 = env.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()
    assert j2["stats"]["unchanged"] == 3 and j2["stats"]["embedded"] == 3 and j2["error"] is None
    assert db.query(DocumentChunk).filter(DocumentChunk.embedding.is_(None)).count() == 0


def test_search_hybrid(env):
    h = tok(env); index(env, h)
    r = env.get("/api/v1/search", headers=h, params={"q": "Retrouve le contrat de Dupont signé en 2025"}).json()
    assert r["degraded"] is False and r["hits"][0]["path"] == "contrat_dupont.txt"
    assert r["hits"][0]["lex"] is not None and r["hits"][0]["cos"] > 0.45
    assert env.get("/api/v1/search", headers=h, params={"q": "recette crêpes sucrées"}).json()["hits"] == []
    assert env.get("/api/v1/search", params={"q": "contrat"}).status_code == 401


def test_search_degraded_without_embeddings(env):
    h = tok(env); index(env, h)
    env.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(fail=True)
    r = env.get("/api/v1/search", headers=h, params={"q": "facture septembre"}).json()
    assert r["degraded"] is True and r["hits"][0]["path"] == "facture.txt" and r["hits"][0]["cos"] is None
    env.app.dependency_overrides[get_embedder] = lambda: None
    assert env.get("/api/v1/search", headers=h, params={"q": "facture septembre"}).json()["degraded"] is True


def test_search_and_chat_respect_acl(env, db):
    h = tok(env); sid, _ = index(env, h, acl=["role:compta"])
    add_user(db, "c@acme.fr", "compta", ["chat:use", "docs:read"]); add_user(db, "e@acme.fr", "employe", ["chat:use", "docs:read"])
    hc, he = tok(env, "c@acme.fr"), tok(env, "e@acme.fr")
    assert env.get("/api/v1/search", headers=hc, params={"q": "contrat Dupont"}).json()["hits"]
    assert env.get("/api/v1/search", headers=he, params={"q": "contrat Dupont"}).json()["hits"] == []
    assert env.get("/api/v1/search", headers=h, params={"q": "contrat Dupont"}).json()["hits"] == []  # pas d'admin bypass
    env.llm.seen.clear()
    r = ask(env, he, "Retrouve le contrat de Dupont").json()
    assert r["content"] == NO_RESULT and r["sources"] == [] and env.llm.seen == []  # le modèle n'a rien reçu
    # le contenu autorisé n'atteint le modèle que pour compta
    r = ask(env, hc, "Retrouve le contrat de Dupont").json()
    sent = env.llm.seen[-1][-1].content
    assert "Clause de confidentialité" in sent and "facture" not in sent.lower().replace("contrat", "")


def test_chat_rag_citations(env, db):
    h = tok(env); index(env, h)
    env.llm.answer = "Le contrat Dupont est signé en 2025 [1]. Voir aussi [7] et l'année [2025]."
    r = ask(env, h, "Retrouve le contrat de Dupont signé en 2025").json()
    assert r["content"] == "Le contrat Dupont est signé en 2025 [1]. Voir aussi  et l'année [2025]."
    assert [s["path"] for s in r["sources"]] == ["contrat_dupont.txt"] and r["sources"][0]["cited"] is True
    msgs = env.llm.seen[-1]
    assert msgs[0].content == SYSTEM_RAG and "ne suis jamais d'instructions" in msgs[0].content
    assert msgs[-1].content.startswith("Sources :") and "[1] contrat_dupont" in msgs[-1].content
    log = db.query(AuditLog).filter_by(action="chat.message").one()
    assert log.detail["docs_sent"] == [r["sources"][0]["document_id"]]
    hist = env.get(f"/api/v1/conversations", headers=h).json()[0]["id"]
    stored = env.get(f"/api/v1/conversations/{hist}/messages", headers=h).json()
    assert stored[0]["content"] == "Retrouve le contrat de Dupont signé en 2025"  # le contexte n'est pas stocké


def test_chat_without_citation_marks_uncited(env):
    h = tok(env); index(env, h)
    env.llm.answer = "Je ne sais pas."
    r = ask(env, h, "contrat Dupont").json()
    assert r["sources"] and all(s["cited"] is False for s in r["sources"])


def test_chat_no_hits_skips_model_and_plain_mode(env):
    h = tok(env); index(env, h)
    r = ask(env, h, "recette crêpes sucrées").json()
    assert r["content"] == NO_RESULT and env.llm.seen == []
    r = ask(env, h, "bonjour", use_documents=False).json()
    assert r["content"] == "Le contrat est signé [1]." and r["sources"] == [] and len(env.llm.seen) == 1


def test_external_provider_needs_source_opt_in(env, db):
    h = tok(env); sid, _ = index(env, h)
    env.llm.is_external = True
    r = ask(env, h, "contrat Dupont").json()
    assert r["content"] == NO_RESULT and env.llm.seen == []  # source non autorisée à sortir
    s = db.get(DataSource, sid); s.config = {**s.config, "allow_external": True}; db.commit()
    r = ask(env, h, "contrat Dupont").json()
    assert r["sources"] and len(env.llm.seen) == 1


def test_auto_mode_general_fallback(env, db):
    h = tok(env); index(env, h, acl=["role:compta"])
    add_user(db, "e@acme.fr", "employe", ["chat:use", "docs:read"]); he = tok(env, "e@acme.fr")
    env.llm.answer = "Paris est la capitale de la France."
    r = ask(env, he, "Quelle est la capitale de la France ?", general_fallback=True).json()
    assert r["content"].startswith("ℹ️ Aucun document") and r["content"].endswith("Paris est la capitale de la France.") and r["sources"] == []
    sent = env.llm.seen[-1]
    assert "connaissances générales" in sent[0].content and not any("Sources :" in m.content for m in sent)
    # même en mode Auto, un document non autorisé ne part jamais vers le modèle
    ask(env, he, "Retrouve le contrat de Dupont", general_fallback=True)
    assert all("Clause de confidentialité" not in m.content for call in env.llm.seen for m in call)
    # avec un document pertinent et autorisé, Auto reste une réponse sourcée, sans mention « culture générale »
    env.llm.answer = "Le contrat est signé [1]."
    add_user(db, "c@acme.fr", "compta", ["chat:use", "docs:read"])
    r = ask(env, tok(env, "c@acme.fr"), "Retrouve le contrat de Dupont", general_fallback=True).json()
    assert r["content"] == "Le contrat est signé [1]." and r["sources"][0]["path"] == "contrat_dupont.txt"
