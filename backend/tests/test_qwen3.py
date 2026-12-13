import json
from types import SimpleNamespace as NS
import httpx
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.services.ai.base import AIError, ChatMessage
from app.services.ai.embeddings import get_embedder
from app.services.ai.ollama import OllamaProvider, ollama_status
from app.services.ai.registry import build_provider, get_provider
from app.services.ai.sanitize import strip_reasoning
from app.services.rag.answer import source_block
from app.services.search.retrieval import Hit
from app.services.rag.budget import PromptTooLong, est, fit_prompt

KEY = "k" * 40
M = [ChatMessage("user", "salut")]


@pytest.mark.parametrize("raw,exp", [
    ("Bonjour", "Bonjour"),
    ("<think>je réfléchis\nlongtemps</think>\n\nBonjour !", "Bonjour !"),
    ("raisonnement implicite</think>Réponse finale", "Réponse finale"),
    ("<THINK>a</THINK>x<think>b</think>y", "xy"),
    ("<think>jamais fermé…", ""),
    ("Début <think>coupé", "Début"),
    ("", ""),
])
def test_strip_reasoning(raw, exp):
    assert strip_reasoning(raw) == exp


def prov(handler, **kw):
    return OllamaProvider("http://x", "qwen3-4b-elysion", transport=httpx.MockTransport(handler), **kw)


def test_payload_and_thinking_removed():
    seen = []

    def h(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": "<think>raisonnement</think>\n\nLa réponse.",
                                                     "thinking": "texte interne"}})
    assert prov(h, num_ctx=4096, num_predict=1024).chat(M) == "La réponse."
    p = seen[0]
    assert p["model"] == "qwen3-4b-elysion" and p["stream"] is False and p["think"] is False
    assert p["options"] == {"num_ctx": 4096, "num_predict": 1024} and p["keep_alive"] == "30m"


def test_think_param_fallback_once():
    seen = []

    def h(req):
        b = json.loads(req.content); seen.append("think" in b)
        if "think" in b:
            return httpx.Response(400, json={"error": "\"m\" does not support thinking"})
        return httpx.Response(200, json={"message": {"content": "ok"}})
    p = prov(h)
    assert p.chat(M) == "ok" and p.chat(M) == "ok"
    assert seen == [True, False, False]  # un seul essai avec think, puis plus jamais


def test_empty_after_stripping_is_error():
    p = prov(lambda r: httpx.Response(200, json={"message": {"content": "<think>bla bla sans fin"}}))
    with pytest.raises(AIError):
        p.chat(M)


def test_other_400_not_swallowed():
    with pytest.raises(AIError):
        prov(lambda r: httpx.Response(400, json={"error": "model not found"})).chat(M)


def test_registry_uses_settings():
    p = build_provider(Settings(secret_key=KEY))
    assert p.model == "qwen3-4b-elysion" and p.num_ctx == 4096 and p.num_predict == 1024 and p.think is False


def test_status():
    tags = {"models": [{"name": "qwen3-4b-elysion:latest"}, {"name": "qwen3-4b-test:latest"}]}
    st = ollama_status("http://x", "qwen3-4b-elysion", "bge-m3",
                       transport=httpx.MockTransport(lambda r: httpx.Response(200, json=tags)))
    assert st["reachable"] and st["chat_model_available"] and st["embed_model_available"] is False
    down = ollama_status("http://x", "m", "e", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert down["reachable"] is False


def H(n, size=1000):
    return Hit(f"c{n}", f"d{n}", 0, "c" * size, cos=0.9, lex=1.0, score=1.0)


def test_fit_prompt_budget():
    docs = {f"d{i}": NS(title=f"t{i}", path=f"p{i}", id=f"d{i}") for i in range(6)}
    hist = [NS(role="user", content=f"m{i} " + "y" * 600) for i in range(10)]
    h2, s2 = fit_prompt("sys" * 50, hist, "question ?", [H(i) for i in range(6)], docs, 4096, 1024)
    total = est("sys" * 50) + est("question ?") + est("Sources :") + est("Question : ") + \
        sum(est(m.content) for m in h2) + sum(est(source_block(i, h, docs)) for i, h in enumerate(s2, 1))
    assert total <= 4096 - 1024 - 64 and len(s2) >= 4 and 0 < len(h2) < len(hist)
    assert h2 == hist[len(hist) - len(h2):]  # on garde les plus récents, ordre conservé
    # contexte minuscule : la meilleure source est tronquée mais conservée
    _, s3 = fit_prompt("s", [], "q", [H(0)], docs, 600, 200)
    assert len(s3) == 1 and len(s3[0].content) < 1000
    with pytest.raises(PromptTooLong):
        fit_prompt("s", [], "q" * 9000, [], docs, 4096, 1024)


@pytest.fixture
def env(client, db):
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key=KEY, ollama_url="http://127.0.0.1:9")  # port fermé
    ov[get_embedder] = lambda: FakeEmbedder()
    ov[get_provider] = lambda: FakeLLM("ok")
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    t = client.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "a@acme.fr", "password": "S3cret!pass"})
    return client, {"Authorization": f"Bearer {t.json()['access_token']}"}


def test_admin_status_endpoint(env):
    c, h = env
    r = c.get("/api/v1/admin/ai/status", headers=h).json()
    assert r["ollama"]["reachable"] is False and r["context_tokens"] == 4096 and r["allow_external_ai"] is False
    assert c.get("/api/v1/admin/ai/status").status_code == 401


def test_too_long_message_413_and_long_history_ok(env):
    c, h = env
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    c.app.dependency_overrides[get_settings] = lambda: Settings(secret_key=KEY, llm_context_tokens=1200,
                                                                llm_reserve_tokens=400)
    r = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "x" * 3000, "use_documents": False})
    assert r.status_code == 413
    assert c.get(f"/api/v1/conversations/{cid}/messages", headers=h).json() == []  # rien de sauvegardé
    c.app.dependency_overrides[get_settings] = lambda: Settings(secret_key=KEY)
    for i in range(6):  # historique gros : doit toujours tenir dans le budget
        r = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": f"{i} " + "z" * 2000,
                                                                              "use_documents": False})
        assert r.status_code == 200


def test_no_think_switch_and_untagged_reasoning_blocked():
    seen = []
    LEAK = "Okay, let's tackle this query. The user asked \"bonjour présente toi\". Wait, the user..."
    def h(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": LEAK}, "done_reason": "length"})
    p = prov(h)
    with pytest.raises(AIError, match="raisonnement"):  # jamais montré à l'utilisateur
        p.chat([ChatMessage("system", "s"), ChatMessage("user", "bonjour")])
    assert seen[0]["messages"][-1]["content"] == "bonjour /no_think" and seen[0]["messages"][0]["content"] == "s"
    ok = prov(lambda r: httpx.Response(200, json={"message": {"content": "Bonjour, je suis ELYSION."}}))
    assert ok.chat(M) == "Bonjour, je suis ELYSION."
    other = OllamaProvider("http://x", "mistral", transport=httpx.MockTransport(lambda r: (seen.append(json.loads(r.content)), httpx.Response(200, json={"message": {"content": "ok"}}))[1]))
    other.chat(M)
    assert not seen[-1]["messages"][-1]["content"].endswith("/no_think")  # uniquement pour Qwen3


def test_small_talk_detection():
    from app.services.search.text import is_small_talk
    for t in ("bonjour présente toi", "Salut !", "merci beaucoup", "qui es-tu ?", "tu peux m'aider ?", "Bonjour ELYSION"):
        assert is_small_talk(t), t
    for t in ("bonjour, retrouve le contrat Dupont", "présente le projet Orion", "facture de septembre"):
        assert not is_small_talk(t), t


def test_greeting_skips_document_search(env):
    c, h = env
    seen = FakeLLM("Bonjour, je suis ELYSION.")
    c.app.dependency_overrides[get_provider] = lambda: seen
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    r = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "bonjour présente toi"}).json()
    assert r["content"] == "Bonjour, je suis ELYSION." and r["sources"] == []
    assert "Sources :" not in seen.seen[-1][-1].content and "ELYSION" in seen.seen[-1][0].content


def test_503_explains_the_cause(env):
    c, h = env
    class Leaky:
        name, is_external = "ollama", False
        def chat(self, m): raise AIError("Le modèle a renvoyé son raisonnement au lieu d'une réponse (vérifiez le gabarit du Modelfile)")
    c.app.dependency_overrides[get_provider] = lambda: Leaky()
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    r = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "capitale de la France ?", "use_documents": False})
    assert r.status_code == 503 and "raisonnement" in r.json()["detail"] and "Modelfile" in r.json()["detail"]
