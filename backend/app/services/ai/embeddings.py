from typing import Protocol
import httpx
from app.core.config import Settings, get_settings
from app.models.entities import EMB_DIM
from app.services.ai.base import AIError


class Embedder(Protocol):
    name: str
    is_external: bool

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _check(vecs, n: int) -> list[list[float]]:
    if not isinstance(vecs, list) or len(vecs) != n or any(len(v) != EMB_DIM for v in vecs):
        raise AIError(f"Embeddings invalides (dimension attendue: {EMB_DIM})")
    return vecs


class OllamaEmbedder:
    name, is_external = "ollama", False

    def __init__(self, url: str, model: str, timeout: float = 120.0, transport: httpx.BaseTransport | None = None):
        self.model = model
        self._c = httpx.Client(base_url=url, timeout=timeout, transport=transport)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            r = self._c.post("/api/embed", json={"model": self.model, "input": texts})
            r.raise_for_status()
            vecs = r.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise AIError(f"Embeddings Ollama indisponibles: {type(e).__name__}") from e
        return _check(vecs, len(texts))


class OpenAICompatEmbedder:
    name, is_external = "openai_compat", True

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None):
        self.model = model
        h = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._c = httpx.Client(base_url=base_url.rstrip("/"), headers=h, timeout=timeout, transport=transport)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            r = self._c.post("/embeddings", json={"model": self.model, "input": texts})
            r.raise_for_status()
            vecs = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
            raise AIError(f"Embeddings externes indisponibles: {type(e).__name__}") from e
        return _check(vecs, len(texts))


def build_embedder(s: Settings) -> Embedder:
    if s.embedding_provider == "ollama":
        return OllamaEmbedder(s.ollama_url, s.ollama_embed_model, s.ollama_timeout)
    if s.embedding_provider == "openai_compat":
        if not s.allow_external_ai:
            raise AIError("Embeddings externes désactivés (ELYSION_ALLOW_EXTERNAL_AI=false)")
        if not (s.openai_base_url and s.openai_embed_model):
            raise AIError("Embeddings externes non configurés")
        return OpenAICompatEmbedder(s.openai_base_url, s.openai_api_key.get_secret_value(), s.openai_embed_model,
                                    s.ollama_timeout)
    raise AIError(f"Fournisseur d'embeddings inconnu: {s.embedding_provider}")


def get_embedder() -> Embedder | None:
    """Dépendance FastAPI (surchargeable). None = indisponible → recherche lexicale seule."""
    try:
        return build_embedder(get_settings())
    except AIError:
        return None
