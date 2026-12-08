import httpx
from app.services.ai.base import AIError, ChatMessage
from app.services.ai.sanitize import strip_reasoning


class OpenAICompatProvider:
    """API compatible OpenAI (vLLM, LM Studio, fournisseurs cloud). Externe par défaut."""
    name = "openai_compat"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0,
                 external: bool = True, transport: httpx.BaseTransport | None = None):
        self.model, self.is_external = model, external
        h = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._c = httpx.Client(base_url=base_url.rstrip("/"), headers=h, timeout=timeout, transport=transport)

    def chat(self, messages: list[ChatMessage]) -> str:
        try:
            r = self._c.post("/chat/completions", json={"model": self.model,
                             "messages": [{"role": m.role, "content": m.content} for m in messages]})
            r.raise_for_status()
            out = strip_reasoning(r.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise AIError(f"Fournisseur IA indisponible ou réponse invalide: {type(e).__name__}") from e
        if not out:
            raise AIError("Réponse vide")
        return out
