from collections import Counter
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Conversation, DataSource, IndexingJob, Message, MessageFeedback, User
from app.security.acl import user_permissions
from app.security.auth import current_user
from app.services.search.access import doc_kind, visible_documents

router = APIRouter(tags=["dashboard"])
DAYS = 14


def _day(dt: datetime) -> str:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d")


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), u: User = Depends(current_user)):
    perms = user_permissions(db, u)
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=DAYS - 1)
    days = [(since + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(DAYS)]
    week = now - timedelta(days=7)
    # --- personnel : uniquement ce que l'utilisateur a le droit de voir ---
    docs = visible_documents(db, u)
    kinds = Counter("email" if doc_kind(d) == "email" else ("attachment" if doc_kind(d) == "email_attachment" else "file") for d in docs)
    my_q = db.scalars(select(Message.created_at).join(Conversation, Conversation.id == Message.conversation_id)
                      .where(Conversation.user_id == u.id, Conversation.tenant_id == u.tenant_id, Message.role == "user",
                             Message.created_at >= since)).all()
    per_day = Counter(_day(t) for t in my_q)
    out = {
        "me": {
            "conversations": db.scalar(select(func.count()).select_from(Conversation).where(Conversation.user_id == u.id)) or 0,
            "questions_7d": sum(1 for t in my_q if (t if t.tzinfo else t.replace(tzinfo=timezone.utc)) >= week),
            "questions_per_day": [{"day": d, "n": per_day.get(d, 0)} for d in days],
        },
        "documents": {"files": kinds["file"], "emails": kinds["email"], "attachments": kinds["attachment"],
                      "errors": sum(1 for d in docs if d.index_state == "error")},
        "org": None,
    }
    # --- entreprise : réservé à l'administration / l'audit ---
    if perms & {"admin:*", "audit:read"}:
        rows = db.execute(select(AuditLog.action, AuditLog.user_id, AuditLog.created_at)
                          .where(AuditLog.tenant_id == u.tenant_id, AuditLog.created_at >= since,
                                 AuditLog.action.in_(["chat.message", "search", "email.search", "login.ok", "login.fail",
                                                      "login.locked", "access.denied", "chat.error"]))).all()
        by = {k: Counter() for k in ("questions", "searches", "logins")}
        for a, _, t in rows:
            k = {"chat.message": "questions", "search": "searches", "email.search": "searches", "login.ok": "logins"}.get(a)
            if k:
                by[k][_day(t)] += 1
        recent = [r for r in rows if (r[2] if r[2].tzinfo else r[2].replace(tzinfo=timezone.utc)) >= week]
        jobs = db.scalars(select(IndexingJob).where(IndexingJob.tenant_id == u.tenant_id)
                          .order_by(IndexingJob.created_at.desc()).limit(20)).all()
        out["org"] = {
            "users": db.scalar(select(func.count()).select_from(User).where(User.tenant_id == u.tenant_id, User.is_active)) or 0,
            "active_users_7d": len({uid for a, uid, _ in recent if a == "chat.message" and uid}),
            "sources": db.scalar(select(func.count()).select_from(DataSource).where(DataSource.tenant_id == u.tenant_id)) or 0,
            "questions_7d": sum(1 for a, _, _ in recent if a == "chat.message"),
            "security_events_7d": sum(1 for a, _, _ in recent if a in ("login.fail", "login.locked", "access.denied")),
            "ai_errors_7d": sum(1 for a, _, _ in recent if a == "chat.error"),
            "failed_jobs": sum(1 for j in jobs if j.status == "failed"),
            "last_index": jobs[0].finished_at if jobs else None,
            "feedback": _feedback(db, u.tenant_id, since),
            "activity": [{"day": d, "questions": by["questions"][d], "searches": by["searches"][d], "logins": by["logins"][d]} for d in days],
        }
    return out


def _feedback(db: Session, tenant_id: str, since: datetime) -> dict:
    """Satisfaction sur la période. Seul le commentaire volontaire est exposé, jamais la question ni la réponse."""
    rows = db.execute(select(MessageFeedback.rating, MessageFeedback.comment, MessageFeedback.created_at)
                      .where(MessageFeedback.tenant_id == tenant_id, MessageFeedback.created_at >= since)
                      .order_by(MessageFeedback.created_at.desc())).all()
    up = sum(1 for r in rows if r[0] > 0)
    down = len(rows) - up
    return {"up": up, "down": down, "rate": round(100 * up / len(rows)) if rows else None,
            "comments": [{"comment": c, "at": t} for r, c, t in rows if r < 0 and c][:10]}
