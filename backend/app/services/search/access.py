from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Document, User
from app.security.acl import acl_allows


def visible_documents(db: Session, u: User, indexed_only: bool = False) -> list[Document]:
    """Documents du tenant que l'utilisateur a le droit de voir. Appelé AVANT toute récupération de contenu."""
    q = select(Document).where(Document.tenant_id == u.tenant_id).order_by(Document.path)
    if indexed_only:
        q = q.where(Document.index_state == "indexed")
    return [d for d in db.scalars(q) if acl_allows(u, d.acl)]
