from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Document, DocumentChunk, User
from app.schemas.sources import ChunkOut, DocumentOut
from app.security.acl import user_permissions
from app.services.search.access import can_read, visible_documents
from app.security.acl import require_perm

router = APIRouter(prefix="/documents", tags=["documents"])




@router.get("", response_model=list[DocumentOut])
def list_docs(db: Session = Depends(get_db), u: User = Depends(require_perm("docs:read"))):
    return visible_documents(db, u)


def _doc(db: Session, u: User, did: str) -> Document:
    d = db.scalar(select(Document).where(Document.id == did, Document.tenant_id == u.tenant_id))
    if not d or not can_read(u, d, user_permissions(db, u)):
        raise HTTPException(404, "Document introuvable")  # 404 : n'indique pas l'existence
    return d


@router.get("/{did}", response_model=DocumentOut)
def get_doc(did: str, db: Session = Depends(get_db), u: User = Depends(require_perm("docs:read"))):
    return _doc(db, u, did)


@router.get("/{did}/chunks", response_model=list[ChunkOut])
def chunks(did: str, db: Session = Depends(get_db), u: User = Depends(require_perm("docs:read"))):
    d = _doc(db, u, did)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="document.read", resource=d.id, detail={"path": d.path}))
    db.commit()
    q = select(DocumentChunk).where(DocumentChunk.document_id == did, DocumentChunk.tenant_id == u.tenant_id)
    return db.scalars(q.order_by(DocumentChunk.position)).all()
