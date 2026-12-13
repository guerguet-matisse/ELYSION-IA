import math
from dataclasses import dataclass
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.models import Document, DocumentChunk, User
from app.services.ai.base import AIError
from app.services.ai.embeddings import Embedder
from app.services.search.access import visible_documents
from app.services.search.rerank import rerank
from app.services.search.text import tokenize

CAND = 20  # candidats par méthode avant fusion
RRF_K = 60


@dataclass
class Hit:
    chunk_id: str
    document_id: str
    position: int
    content: str
    cos: float | None = None
    lex: float | None = None
    score: float = 0.0
    rerank: float | None = None


def _cols():
    c = DocumentChunk
    return c.id, c.document_id, c.position, c.content


class PyRetriever:
    """Générique (SQLite/dev/tests) : calcul en Python sur les seuls chunks autorisés."""

    def _rows(self, db, tenant_id, doc_ids, with_emb=False):
        cols = _cols() + ((DocumentChunk.embedding,) if with_emb else ())
        q = select(*cols).where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id.in_(doc_ids))
        if with_emb:
            q = q.where(DocumentChunk.embedding.is_not(None))
        return db.execute(q).all()

    def vector(self, db, tenant_id, doc_ids, qvec, n=CAND) -> list[Hit]:
        qn = math.sqrt(sum(x * x for x in qvec)) or 1.0
        out = []
        for cid, did, pos, txt, emb in self._rows(db, tenant_id, doc_ids, True):
            if not emb:
                continue
            en = math.sqrt(sum(x * x for x in emb)) or 1.0
            out.append(Hit(cid, did, pos, txt, cos=sum(a * b for a, b in zip(qvec, emb)) / (qn * en)))
        return sorted(out, key=lambda h: -h.cos)[:n]

    def lexical(self, db, tenant_id, doc_ids, query, n=CAND) -> list[Hit]:
        qt = set(tokenize(query))
        if not qt:
            return []
        out = []
        for cid, did, pos, txt in self._rows(db, tenant_id, doc_ids):
            m = len(qt & set(tokenize(txt)))
            if m:
                out.append(Hit(cid, did, pos, txt, lex=m / len(qt)))
        return sorted(out, key=lambda h: -h.lex)[:n]


class PgRetriever:
    """PostgreSQL : pgvector (cosinus) + recherche plein texte française. Tri/limite faits en SQL."""

    @staticmethod
    def vector_stmt(tenant_id, doc_ids, qvec, n=CAND):
        d = DocumentChunk.embedding.cosine_distance(qvec)
        return (select(*_cols(), d.label("dist"))
                .where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id.in_(doc_ids),
                       DocumentChunk.embedding.is_not(None))
                .order_by(d).limit(n))

    @staticmethod
    def lexical_stmt(tenant_id, doc_ids, tokens, n=CAND):
        tsq = func.to_tsquery("french", " | ".join(tokens))
        tsv = func.to_tsvector("french", func.elysion_unaccent(DocumentChunk.content))  # = expression de l'index
        rank = func.ts_rank_cd(tsv, tsq)
        return (select(*_cols(), rank.label("rank"))
                .where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id.in_(doc_ids), tsv.op("@@")(tsq))
                .order_by(rank.desc()).limit(n))

    def vector(self, db, tenant_id, doc_ids, qvec, n=CAND) -> list[Hit]:
        return [Hit(r[0], r[1], r[2], r[3], cos=1.0 - float(r[4]))
                for r in db.execute(self.vector_stmt(tenant_id, doc_ids, qvec, n))]

    def lexical(self, db, tenant_id, doc_ids, query, n=CAND) -> list[Hit]:
        toks = tokenize(query)  # sans accents, comme l'index (« procedure » trouve « procédure »)
        if not toks:
            return []
        return [Hit(r[0], r[1], r[2], r[3], lex=float(r[4]))
                for r in db.execute(self.lexical_stmt(tenant_id, doc_ids, toks, n))]


def fuse(vec: list[Hit], lex: list[Hit], min_cos: float, top_k: int, per_doc: int = 2) -> list[Hit]:
    """Reciprocal Rank Fusion + garde de pertinence + diversité par document."""
    by: dict[str, Hit] = {}
    for lst in (vec, lex):
        for rank, h in enumerate(lst):
            m = by.setdefault(h.chunk_id, h)
            if m is not h:
                m.cos = m.cos if m.cos is not None else h.cos
                m.lex = m.lex if m.lex is not None else h.lex
            m.score += 1.0 / (RRF_K + rank + 1)
    keep = [h for h in by.values() if h.lex is not None or (h.cos is not None and h.cos >= min_cos)]
    out, count = [], {}
    for h in sorted(keep, key=lambda h: -h.score):
        if count.get(h.document_id, 0) < per_doc:
            count[h.document_id] = count.get(h.document_id, 0) + 1
            out.append(h)
    return out[:top_k]


def hybrid_search(db: Session, u: User, query: str, embedder: Embedder | None, top_k: int, min_cos: float,
                  reranker=None, candidates: int = 18, min_rerank: float | None = None,
                  conversation_id: str | None = None, only: set[str] | None = None):
    """→ (hits, degraded, documents_visibles_par_id). ACL appliquées avant toute lecture de chunk.
    only : restreint la recherche à ces documents (toujours parmi ceux autorisés)."""
    docs = {d.id: d for d in visible_documents(db, u, indexed_only=True, conversation_id=conversation_id)
            if only is None or d.id in only}
    if not docs:
        return [], False, docs
    ids = list(docs)
    r = PgRetriever() if db.get_bind().dialect.name == "postgresql" else PyRetriever()
    qvec, degraded = None, False
    try:
        if embedder is None:
            raise AIError("pas d'embedder")
        qvec = embedder.embed([query])[0]
    except AIError:
        degraded = True
    vec = r.vector(db, u.tenant_id, ids, qvec) if qvec else []
    lex = r.lexical(db, u.tenant_id, ids, query)
    if reranker is None:
        return fuse(vec, lex, min_cos, top_k), degraded, docs
    pool = fuse(vec, lex, min_cos, max(candidates, top_k), per_doc=4)  # plus large : le modèle fait le tri final
    hits, _ = rerank(reranker, query, pool, top_k, min_rerank)
    return hits, degraded, docs
