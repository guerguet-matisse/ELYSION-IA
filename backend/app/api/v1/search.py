from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import AuditLog, User
from app.schemas.search import SearchHit, SearchOut
from app.security.acl import require_perm
from app.services.ai.embeddings import Embedder, get_embedder
from app.services.search.rerank import get_reranker
from app.services.search.retrieval import hybrid_search

router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=SearchOut)
def search(q: str = Query(min_length=2, max_length=500), limit: int = Query(10, ge=1, le=30),
           db: Session = Depends(get_db), u: User = Depends(require_perm("docs:read")), s: Settings = Depends(get_settings),
           emb: Embedder | None = Depends(get_embedder), rr=Depends(get_reranker)):
    hits, degraded, docs = hybrid_search(db, u, q, emb, limit, s.rag_min_cosine, rr, max(s.rerank_candidates, limit), s.rerank_min_score)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="search", resource=q[:200],
                    detail={"results": len(hits), "docs": sorted({h.document_id for h in hits}), "degraded": degraded}))
    db.commit()
    return SearchOut(degraded=degraded, hits=[SearchHit(
        document_id=h.document_id, title=docs[h.document_id].title, path=docs[h.document_id].path,
        position=h.position, excerpt=h.content[:300], cos=h.cos, lex=h.lex, score=round(h.score, 5), rerank=h.rerank) for h in hits])
