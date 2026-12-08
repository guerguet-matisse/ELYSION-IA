from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Conversation, Message, User
from app.schemas.chat import ConversationOut, MessageIn, MessageOut
from app.security.auth import current_user
from app.services.ai.base import AIError, ChatMessage, ChatProvider
from app.services.ai.registry import get_provider

router = APIRouter(prefix="/conversations", tags=["chat"])
SYSTEM = ("Tu es ELYSION, assistant professionnel d'entreprise. Réponds en français, de façon concise. "
          "Tu n'as pour l'instant accès à aucun document ni e-mail de l'entreprise : "
          "n'invente jamais de document, d'e-mail ou de fait ; dis-le si tu ne sais pas.")
HISTORY = 20


def _conv(db: Session, u: User, cid: str) -> Conversation:
    c = db.scalar(select(Conversation).where(Conversation.id == cid, Conversation.tenant_id == u.tenant_id,
                                             Conversation.user_id == u.id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation introuvable")
    return c


@router.post("", response_model=ConversationOut, status_code=201)
def create(db: Session = Depends(get_db), u: User = Depends(current_user)):
    c = Conversation(tenant_id=u.tenant_id, user_id=u.id)
    db.add(c); db.commit()
    return c


@router.get("", response_model=list[ConversationOut])
def list_(db: Session = Depends(get_db), u: User = Depends(current_user)):
    q = select(Conversation).where(Conversation.tenant_id == u.tenant_id, Conversation.user_id == u.id)
    return db.scalars(q.order_by(Conversation.created_at.desc())).all()


@router.get("/{cid}/messages", response_model=list[MessageOut])
def messages(cid: str, db: Session = Depends(get_db), u: User = Depends(current_user)):
    _conv(db, u, cid)
    return db.scalars(select(Message).where(Message.conversation_id == cid, Message.tenant_id == u.tenant_id)
                      .order_by(Message.created_at, Message.id)).all()


@router.delete("/{cid}", status_code=204)
def delete(cid: str, db: Session = Depends(get_db), u: User = Depends(current_user)):
    db.delete(_conv(db, u, cid)); db.commit()


@router.post("/{cid}/messages", response_model=MessageOut)
def send(cid: str, body: MessageIn, db: Session = Depends(get_db), u: User = Depends(current_user),
         ai: ChatProvider = Depends(get_provider)):
    c = _conv(db, u, cid)
    hist = db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.created_at.desc(),
                      Message.id.desc()).limit(HISTORY)).all()[::-1]
    msgs = [ChatMessage("system", SYSTEM)] + [ChatMessage(m.role, m.content) for m in hist] + \
           [ChatMessage("user", body.content)]
    try:
        answer = ai.chat(msgs)
    except AIError as e:
        db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.error", resource=cid, detail={"err": str(e)}))
        db.commit()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Moteur IA indisponible")
    t0 = datetime.now(timezone.utc)
    last = hist[-1].created_at if hist else None
    if last is not None:
        last = last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last
        t0 = max(t0, last + timedelta(milliseconds=1))  # ordre strict, indépendant de la résolution d'horloge
    um = Message(tenant_id=u.tenant_id, conversation_id=cid, role="user", content=body.content, created_at=t0)
    am = Message(tenant_id=u.tenant_id, conversation_id=cid, role="assistant", content=answer or "(réponse vide)",
                 created_at=t0 + timedelta(milliseconds=1))
    db.add_all([um, am])
    if c.title == "Nouvelle conversation":
        c.title = body.content[:60]
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.message", resource=cid,
                    detail={"provider": ai.name, "external": ai.is_external}))
    db.commit()
    return am
