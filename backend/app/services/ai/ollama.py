import httpx
from app.services.ai.base import AIError, ChatMessage


class OllamaProvider:
    name = "ollama"
    is_external = False

    def __init__(self, url: str, model: str, timeout: float = 120.0, transport: httpx.BaseTransport | None = None):
        self.model = model
        self._c = httpx.Client(base_url=url, timeout=timeout, transport=transport)

    def chat(self, messages: list[ChatMessage]) -> str:
        try:
            r = self._c.post("/api/chat", json={"model": self.model, "stream": False,
                             "messages": [{"role": m.role, "content": m.content} for m in messages]})
            r.raise_for_status()
            out = r.json()["message"]["content"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise AIError(f"Ollama indisponible ou réponse invalide: {type(e).__name__}") from e
        return out.strip()
