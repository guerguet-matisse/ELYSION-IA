from sqlalchemy.orm import Session
from app.models import AuditLog


def log(db: Session, tenant_id: str, user_id: str | None, action: str, resource: str = "", ip: str | None = None,
        detail: dict | None = None) -> None:
    db.add(AuditLog(tenant_id=tenant_id, user_id=user_id, action=action, resource=resource[:200], ip=ip,
                    detail=detail or {}))
