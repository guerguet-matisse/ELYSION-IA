import json
import httpx
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, Message
from app.services.ai.base import AIError, ChatMessage
from app.services.ai.embeddings import get_embedder
from app.services.ai.ollama import OllamaProvider
from app.services.ai.registry import get_provider
from app.services.ai.sanitize import ReasoningFilter

M = [ChatMessage("user", "salut")]


def run_filter(pieces):
    f = ReasoningFilter()
    return "".join(f.feed(p) for p in pieces) + f.close()


@pytest.mark.parametrize("pieces,exp", [
    (["Bon", "jour ", "Matisse."], "Bonjour Matisse."),
    (["<th", "ink>je réfléchis", " longtemps</th", "ink>\n\nRé", "ponse."], "Réponse."),
    (["raisonnement implicite ", "</think>", "Réponse finale"], "Réponse finale"),
    (["   <think>\n\n</think>\n\n", "Directe."], "Directe."),
    (["Une réponse française assez longue pour dépasser le seuil de décision du filtre, ", "puis la suite."],
     "Une réponse française assez longue pour dépasser le seuil de décision du filtre, puis la suite."),
])
def test_reasoning_filter(pieces, exp):
    assert run_filter(pieces) == exp


def test_reasoning_filter_blocks_raw_reasoning_and_unfinished_think():
    with pytest.raises(AIError, match="raisonnement"):
        run_filter(["Okay, let's tackle this query. The user asked something and I need to think carefully about it now."])
    with pytest.raises(AIError):
        run_filter(["<think>je n'en finis pas"])
    f = ReasoningFilter()
    leaked = "".join(f.feed(p) for p in ["<think>", "secret interne " * 50])
    assert leaked == "" and len(f.buf) <= 16  # jamais transmis ; seule une fin de 16 car. est gardée pour repérer </think>


def ndjson(*objs):
    return "\n".join(json.dumps(o) for o in objs).encode()


def test_ollama_stream_and_think_fallback():
    seen = []
    def h(req):
        b = json.loads(req.content); seen.append(b)
        if "think" in b:
            return httpx.Response(400, json={"error": "model does not support thinking"})
        return httpx.Response(200, content=ndjson({"message": {"content": "<think>x</think>Bon"}}, {"message": {"content": "jour"}},
                                                  {"message": {"content": ""}, "done": True}))
    p = OllamaProvider("http://x", "qwen3-4b-elysion", transport=httpx.MockTransport(h))
    assert "".join(p.stream(M)) == "Bonjour"
    assert seen[0]["stream"] is True and "think" in seen[0] and "think" not in seen[1]
    err = OllamaProvider("http://x", "m", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=ndjson({"error": "model not found"}))))
    with pytest.raises(AIError, match="model not found"):
        list(err.stream(M))
    with pytest.raises(AIError):
        list(OllamaProvider("http://x", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500))).stream(M))


class StreamLLM(FakeLLM):
    def __init__(self, pieces, fail_after=None):
        super().__init__("".join(pieces)); self.pieces, self.fail_after = pieces, fail_after

    def stream(self, messages):
        self.seen.append(messages)
        for i, p in enumerate(self.pieces):
            if self.fail_after is not None and i == self.fail_after:
                raise AIError("coupure")
            yield p


def events(text):
    out = []
    for block in text.strip().split("\n\n"):
        ev = dict(l.split(": ", 1) for l in block.splitlines())
        out.append((ev["event"], json.loads(ev["data"])))
    return out


@pytest.fixture
def env(client, db, tmp_path):
    root = tmp_path / "d"; root.mkdir()
    (root / "procedure.txt").write_text("Procédure de maintenance des machines : graisser les axes chaque mois.", encoding="utf-8")
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)])
    ov[get_embedder] = lambda: FakeEmbedder()
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    h = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "a@acme.fr", "password": "S3cret!pass"}).json()["access_token"]}
    sid = client.post("/api/v1/data-sources", headers=h, json={"name": "S", "root": str(root)}).json()["id"]
    client.post(f"/api/v1/data-sources/{sid}/index", headers=h)
    return client, h


def post(c, h, content, **kw):
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    return cid, c.post(f"/api/v1/conversations/{cid}/messages/stream", headers=h, json={"content": content, **kw})


def test_stream_rag_deltas_then_final_message_with_sources(env, db):
    c, h = env
    llm = StreamLLM(["Il faut ", "graisser les axes ", "chaque mois [1] [9]."])
    c.app.dependency_overrides[get_provider] = lambda: llm
    cid, r = post(c, h, "Retrouve la procédure de maintenance des machines")
    assert r.headers["content-type"].startswith("text/event-stream") and r.headers["x-accel-buffering"] == "no"
    ev = events(r.text)
    assert [e for e, _ in ev] == ["delta", "delta", "delta", "done"]
    assert "".join(d["t"] for e, d in ev if e == "delta") == "Il faut graisser les axes chaque mois [1] [9]."
    done = ev[-1][1]
    assert done["content"] == "Il faut graisser les axes chaque mois [1] ." and done["sources"][0]["path"] == "procedure.txt"
    assert "Sources :" in llm.seen[-1][-1].content  # contexte documentaire bien envoyé
    stored = c.get(f"/api/v1/conversations/{cid}/messages", headers=h).json()
    assert [m["role"] for m in stored] == ["user", "assistant"] and stored[1]["content"] == done["content"]
    assert db.query(AuditLog).filter_by(action="chat.message").one().detail["streamed"] is True


def test_stream_no_result_and_general_fallback(env):
    c, h = env
    c.app.dependency_overrides[get_provider] = lambda: StreamLLM(["Paris."])
    _, r = post(c, h, "recette des crêpes sucrées")
    ev = events(r.text)
    assert [e for e, _ in ev] == ["done"] and ev[0][1]["content"].startswith("Je n'ai trouvé aucun document")
    _, r = post(c, h, "recette des crêpes sucrées", general_fallback=True)
    assert events(r.text)[-1][1]["content"].startswith("ℹ️ Aucun document")


def test_stream_error_midway_saves_nothing(env, db):
    c, h = env
    c.app.dependency_overrides[get_provider] = lambda: StreamLLM(["Début ", "suite"], fail_after=1)
    cid, r = post(c, h, "bonjour", use_documents=False)
    ev = events(r.text)
    assert ev[0] == ("delta", {"t": "Début "}) and ev[-1][0] == "error" and "coupure" in ev[-1][1]["detail"]
    assert c.get(f"/api/v1/conversations/{cid}/messages", headers=h).json() == []
    assert db.query(AuditLog).filter_by(action="chat.error").count() == 1


def test_stream_errors_before_streaming_are_http(env):
    c, h = env
    c.app.dependency_overrides[get_provider] = lambda: StreamLLM(["x"])
    assert c.post("/api/v1/conversations/inconnue/messages/stream", headers=h, json={"content": "x"}).status_code == 404
    assert c.post("/api/v1/conversations/x/messages/stream", json={"content": "x"}).status_code == 401
    c.app.dependency_overrides[get_settings] = lambda: Settings(secret_key="k" * 40, llm_context_tokens=1200, llm_reserve_tokens=400)
    _, r = post(c, h, "x" * 3000, use_documents=False)
    assert r.status_code == 413


def test_provider_without_stream_falls_back(env):
    c, h = env
    c.app.dependency_overrides[get_provider] = lambda: FakeLLM("Réponse en un bloc.")
    _, r = post(c, h, "bonjour", use_documents=False)
    assert [e for e, _ in events(r.text)] == ["delta", "done"] and events(r.text)[-1][1]["content"] == "Réponse en un bloc."
