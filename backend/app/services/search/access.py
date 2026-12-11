from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Document, User
from app.security.acl import acl_allows, user_permissions


def doc_kind(d: Document) -> str:
    return (d.meta or {}).get("kind", "file")


def can_read(u: User, d: Document, perms: set[str]) -> bool:
    """ACL de la source ET permission de la famille : docs:read pour les fichiers, emails:read pour les e-mails."""
    need = "emails:read" if doc_kind(d).startswith("email") else "docs:read"
    return ("admin:*" in perms or need in perms) and acl_allows(u, d.acl)


def visible_documents(db: Session, u: User, indexed_only: bool = False) -> list[Document]:
    """Documents du tenant que l'utilisateur a le droit de voir. Appelé AVANT toute récupération de contenu."""
    perms = user_permissions(db, u)
    q = select(Document).where(Document.tenant_id == u.tenant_id).order_by(Document.path)
    if indexed_only:
        q = q.where(Document.index_state == "indexed")
    return [d for d in db.scalars(q) if can_read(u, d, perms)]
