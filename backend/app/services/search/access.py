from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Document, User
from app.security.acl import acl_allows, user_permissions

NEED = {"email": "emails:read", "email_attachment": "emails:read", "upload": "chat:use"}


def doc_kind(d: Document) -> str:
    return (d.meta or {}).get("kind", "file")


def can_read(u: User, d: Document, perms: set[str]) -> bool:
    """ACL ET permission de la famille : docs:read (fichiers), emails:read (e-mails), chat:use (fichier joint au chat)."""
    need = NEED.get(doc_kind(d), "docs:read")
    return ("admin:*" in perms or need in perms) and acl_allows(u, d.acl)


def visible_documents(db: Session, u: User, indexed_only: bool = False, conversation_id: str | None = None) -> list[Document]:
    """Documents du tenant que l'utilisateur a le droit de voir. Appelé AVANT toute récupération de contenu.
    Les fichiers joints à une conversation ne sont visibles que dans CETTE conversation."""
    perms = user_permissions(db, u)
    q = select(Document).where(Document.tenant_id == u.tenant_id).order_by(Document.path)
    if indexed_only:
        q = q.where(Document.index_state == "indexed")
    return [d for d in db.scalars(q) if can_read(u, d, perms)
            and (doc_kind(d) != "upload" or (conversation_id is not None and (d.meta or {}).get("conversation_id") == conversation_id))]
