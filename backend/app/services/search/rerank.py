"""Reranking : un modèle « cross-encoder » relit chaque couple (question, passage) et reclasse les candidats.
Exécuté localement (ONNX, CPU), aucune donnée ne sort. Le modèle est téléchargé une seule fois puis mis en cache."""
import logging
import threading
from typing import Protocol
from fastapi import Depends
from app.core.config import Settings, get_settings

log = logging.getLogger("elysion.rerank")


class RerankError(Exception):
    pass


class Reranker(Protocol):
    name: str

    def scores(self, query: str, passages: list[str]) -> list[float]: ...


class FastEmbedReranker:
    name = "fastembed"

    def __init__(self, model: str, cache_dir: str | None = None):
        self.model, self.cache_dir, self._enc, self._lock = model, cache_dir or None, None, threading.Lock()

    def _load(self):
        if self._enc is None:
            with self._lock:
                if self._enc is None:
                    try:
                        from fastembed.rerank.cross_encoder import TextCrossEncoder
                        self._enc = TextCrossEncoder(model_name=self.model, cache_dir=self.cache_dir)
                    except Exception as e:  # modèle absent hors ligne, téléchargement refusé…
                        raise RerankError(f"Modèle de reranking indisponible ({type(e).__name__}: {str(e)[:200]})") from e
        return self._enc

    def scores(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        try:
            return [float(x) for x in self._load().rerank(query, passages)]
        except RerankError:
            raise
        except Exception as e:
            raise RerankError(f"Reranking impossible ({type(e).__name__})") from e


_cache: dict[tuple, Reranker] = {}


def get_reranker(s: Settings = Depends(get_settings)) -> Reranker | None:
    """Dépendance FastAPI (surchargeable). Instance partagée : le modèle n'est chargé qu'une fois par processus."""
    if s.reranker != "fastembed":
        return None
    key = (s.rerank_model, s.rerank_cache_dir)
    if key not in _cache:
        _cache[key] = FastEmbedReranker(s.rerank_model, s.rerank_cache_dir)
    return _cache[key]


def rerank(reranker: Reranker | None, query: str, hits: list, top_k: int, min_score: float | None = None,
           per_doc: int = 2) -> tuple[list, bool]:
    """→ (hits reclassés et tronqués, reranking_effectué). En cas d'échec : ordre initial conservé (jamais bloquant)."""
    if reranker is None or len(hits) <= 1:
        return hits[:top_k], False
    try:
        sc = reranker.scores(query, [h.content for h in hits])
    except RerankError as e:
        log.warning("reranking ignoré : %s", e)
        return hits[:top_k], False
    for h, v in zip(hits, sc):
        h.rerank = v
    ordered = sorted(hits, key=lambda h: -h.rerank)
    if min_score is not None:
        ordered = [h for h in ordered if h.rerank >= min_score]
    out, count = [], {}
    for h in ordered:
        if count.get(h.document_id, 0) < per_doc:
            count[h.document_id] = count.get(h.document_id, 0) + 1
            out.append(h)
    return out[:top_k], True
