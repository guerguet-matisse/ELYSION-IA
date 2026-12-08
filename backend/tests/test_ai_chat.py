import httpx
import pytest
from app.cli import create_tenant
from app.core.config import Settings
from app.services.ai.base import AIError, ChatMessage
from app.services.ai.ollama import OllamaProvider
from app.services.ai.openai_compat import OpenAICompatProvider
from app.services.ai.registry import build_provider, get_provider
from app.models import AuditLog

KEY = "k" * 40


class Fake:
    name, is_external = "fake", False

    def __init__(self, fail=False): self.fail, self.seen = fail, []

    def chat(self, messages):
        self.seen.append(messages)
        if self.fail:
            raise AIError("down")
        return "Bonjour !"


def auth(client, db, tenant="Acme", email="a@a.fr"):
    create_tenant(db, tenant, email, "S3cret!pass")
    t = client.post("/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": "S3cret!pass"}).json()
    return {"Authorization": f"Bearer {t['access_token']}"}


def test_ollama_provider():
    def h(req):
        assert req.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": " salut "}})
    p = OllamaProvider("http://x", "m", transport=httpx.MockTransport(h))
    assert p.chat([ChatMessage("user", "hi")]) == "salut"


def test_ollama_down():
    p = OllamaProvider("http://x", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(AIError):
        p.chat([ChatMessage("user", "hi")])


def test_openai_compat():
    p = OpenAICompatProvider("http://x/v1", "k", "m", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})))
    assert p.chat([ChatMessage("user", "hi")]) == "ok" and p.is_external


def test_external_blocked_by_default():
    s = Settings(secret_key=KEY, ai_provider="openai_compat", openai_base_url="http://x", openai_model="m")
    with pytest.raises(AIError):
        build_provider(s)
    s2 = Settings(secret_key=KEY, ai_provider="openai_compat", openai_base_url="http://x", openai_model="m",
                  allow_external_ai=True)
    assert build_provider(s2).is_external


def test_chat_flow(client, db):
    ai = Fake(); client.app.dependency_overrides[get_provider] = lambda: ai
    h = auth(client, db)
    cid = client.post("/api/v1/conversations", headers=h).json()["id"]
    r = client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"use_documents": False, "content": "Salut"})
    assert r.status_code == 200 and r.json()["content"] == "Bonjour !"
    client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"use_documents": False, "content": "Encore"})
    assert [m.role for m in ai.seen[1]] == ["system", "user", "assistant", "user"]
    msgs = client.get(f"/api/v1/conversations/{cid}/messages", headers=h).json()
    assert [m["role"] for m in msgs] == ["user", "assistant"] * 2
    assert client.get("/api/v1/conversations", headers=h).json()[0]["title"] == "Salut"
    assert db.query(AuditLog).filter_by(action="chat.message").count() == 2
    assert client.delete(f"/api/v1/conversations/{cid}", headers=h).status_code == 204
    assert client.get(f"/api/v1/conversations/{cid}/messages", headers=h).status_code == 404


def test_chat_ai_down(client, db):
    client.app.dependency_overrides[get_provider] = lambda: Fake(fail=True)
    h = auth(client, db)
    cid = client.post("/api/v1/conversations", headers=h).json()["id"]
    r = client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"use_documents": False, "content": "x"})
    assert r.status_code == 503
    assert client.get(f"/api/v1/conversations/{cid}/messages", headers=h).json() == []


def test_conversation_isolation(client, db):
    client.app.dependency_overrides[get_provider] = lambda: Fake()
    h1 = auth(client, db, "A", "u@a.fr"); h2 = auth(client, db, "B", "u@b.fr")
    cid = client.post("/api/v1/conversations", headers=h1).json()["id"]
    assert client.get(f"/api/v1/conversations/{cid}/messages", headers=h2).status_code == 404
    assert client.post(f"/api/v1/conversations/{cid}/messages", headers=h2, json={"use_documents": False, "content": "x"}).status_code == 404
    assert client.get("/api/v1/conversations", headers=h2).json() == []


def test_requires_auth_and_validation(client, db):
    assert client.post("/api/v1/conversations").status_code == 401
    client.app.dependency_overrides[get_provider] = lambda: Fake()
    h = auth(client, db)
    cid = client.post("/api/v1/conversations", headers=h).json()["id"]
    assert client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"use_documents": False, "content": ""}).status_code == 422


def test_order_with_frozen_clock(client, db, monkeypatch):
    import app.api.v1.chat as chat
    from datetime import datetime, timezone
    class FrozenDT(datetime):
        @classmethod
        def now(cls, tz=None): return datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(chat, "datetime", FrozenDT)
    client.app.dependency_overrides[get_provider] = lambda: Fake()
    h = auth(client, db)
    cid = client.post("/api/v1/conversations", headers=h).json()["id"]
    for t in ("a", "b", "c"):
        client.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"use_documents": False, "content": t})
    msgs = client.get(f"/api/v1/conversations/{cid}/messages", headers=h).json()
    assert [m["role"] for m in msgs] == ["user", "assistant"] * 3
