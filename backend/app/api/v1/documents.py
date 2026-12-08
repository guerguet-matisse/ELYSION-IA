from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import Document, DocumentChunk, User
from app.schemas.sources import DocumentOut
from app.security.acl import acl_allows
from app.security.auth import current_user

router = APIRouter(prefix="/documents", tags=["documents"])


def _visible(db: Session, u: User) -> list[Document]:
    rows = db.scalars(select(Document).where(Document.tenant_id == u.tenant_id).order_by(Document.path)).all()
    return [d for d in rows if acl_allows(u, d.acl)]  # filtrage backend, avant toute sortie


@router.get("", response_model=list[DocumentOut])
def list_docs(db: Session = Depends(get_db), u: User = Depends(current_user)):
    return _visible(db, u)


@router.get("/{did}", response_model=DocumentOut)
def get_doc(did: str, db: Session = Depends(get_db), u: User = Depends(current_user)):
    d = db.scalar(select(Document).where(Document.id == did, Document.tenant_id == u.tenant_id))
    if not d or not acl_allows(u, d.acl):
        raise HTTPException(404, "Document introuvable")  # 404 : n'indique pas l'existence
    return d
