from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Conversation, Message, User
from app.schemas.chat import ConversationOut, MessageIn, MessageOut
from app.security.acl import require_perm
from app.security.ratelimit import enforce
from app.core.config import Settings, get_settings
from app.services.ai.base import AIError, ChatMessage, ChatProvider
from app.services.ai.embeddings import Embedder, get_embedder
from app.services.rag.budget import PromptTooLong, fit_prompt
from app.services.rag.answer import NO_RESULT, SYSTEM_RAG, build_context, finalize, provider_filter
from app.services.search.retrieval import hybrid_search
from app.services.search.text import is_small_talk
from app.services.ai.registry import get_provider

router = APIRouter(prefix="/conversations", tags=["chat"])
SYSTEM = ("Tu es ELYSION, l'assistant IA privé de l'entreprise : tu retrouves et résumes ses documents et e-mails en citant tes sources. "
          "Réponds en français, de façon concise, directement, sans exposer ton raisonnement. "
          "Aucun document n'accompagne ce message : n'invente jamais de document, d'e-mail ou de fait ; "
          "dis-le si tu ne sais pas.")
SYSTEM_GENERAL = ("Tu es ELYSION, l'assistant IA privé de l'entreprise. Réponds en français, clairement et directement, "
                  "sans exposer ton raisonnement, avec tes connaissances générales. Tu n'as reçu aucun document de "
                  "l'entreprise pour cette question : n'en cite aucun et n'invente aucun fait sur l'entreprise. "
                  "Si tu n'es pas sûr d'une information, dis-le.")
GENERAL_NOTE = "ℹ️ Aucun document de l'entreprise ne correspond : réponse de culture générale, à vérifier.\n\n"
HISTORY = 20


def _conv(db: Session, u: User, cid: str) -> Conversation:
    c = db.scalar(select(Conversation).where(Conversation.id == cid, Conversation.tenant_id == u.tenant_id,
                                             Conversation.user_id == u.id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation introuvable")
    return c


@router.post("", response_model=ConversationOut, status_code=201)
def create(db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    c = Conversation(tenant_id=u.tenant_id, user_id=u.id)
    db.add(c); db.commit()
    return c


@router.get("", response_model=list[ConversationOut])
def list_(db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    q = select(Conversation).where(Conversation.tenant_id == u.tenant_id, Conversation.user_id == u.id)
    return db.scalars(q.order_by(Conversation.created_at.desc())).all()


@router.get("/{cid}/messages", response_model=list[MessageOut])
def messages(cid: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    _conv(db, u, cid)
    return db.scalars(select(Message).where(Message.conversation_id == cid, Message.tenant_id == u.tenant_id)
                      .order_by(Message.created_at, Message.id)).all()


@router.delete("/{cid}", status_code=204)
def delete(cid: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    db.delete(_conv(db, u, cid)); db.commit()


@router.post("/{cid}/messages", response_model=MessageOut)
def send(cid: str, body: MessageIn, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use")),
         ai: ChatProvider = Depends(get_provider), emb: Embedder | None = Depends(get_embedder),
         s: Settings = Depends(get_settings)):
    enforce(f"chat:{u.id}", s.chat_rate_per_min)  # le LLM local est la ressource rare
    c = _conv(db, u, cid)
    hist = db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.created_at.desc(),
                      Message.id.desc()).limit(HISTORY)).all()[::-1]
    prev_t = hist[-1].created_at if hist else None
    hits, docs, degraded, sources = [], {}, False, []
    use_docs = body.use_documents and not is_small_talk(body.content)
    if use_docs:  # ACL appliquées dans hybrid_search, avant toute lecture de contenu
        hits, degraded, docs = hybrid_search(db, u, body.content, emb, s.rag_top_k, s.rag_min_cosine)
        hits = provider_filter(db, hits, docs, ai.is_external)
    general = False
    if use_docs and not hits and body.general_fallback:  # mode « Auto » : réponse générale, sans aucun document
        use_docs, general = False, True
    if use_docs and not hits:  # rien de pertinent et autorisé : le modèle n'est pas appelé
        answer = NO_RESULT + (" (recherche sémantique indisponible)" if degraded else "")
        provider = None
    else:
        system = SYSTEM_RAG if use_docs else (SYSTEM_GENERAL if general or not body.use_documents else SYSTEM)
        try:
            hist, hits = fit_prompt(system, hist, body.content, hits, docs, s.llm_context_tokens, s.llm_reserve_tokens)
        except PromptTooLong as e:
            raise HTTPException(413,
                                f"Message trop long pour le modèle (maximum environ {e.max_chars} caractères)")
        last = body.content if not hits else build_context(hits, docs) + "\n\nQuestion : " + body.content
        msgs = [ChatMessage("system", system)] + [ChatMessage(m.role, m.content) for m in hist] + \
               [ChatMessage("user", last)]
        provider = ai.name
        try:
            answer = ai.chat(msgs)
        except AIError as e:
            db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.error", resource=cid,
                            detail={"err": str(e)}))
            db.commit()
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Moteur IA indisponible : {e}")
        if hits:
            answer, sources = finalize(answer, hits, docs)
        if general:
            answer = GENERAL_NOTE + answer
    t0 = datetime.now(timezone.utc)
    if prev_t is not None:
        prev_t = prev_t.replace(tzinfo=timezone.utc) if prev_t.tzinfo is None else prev_t
        t0 = max(t0, prev_t + timedelta(milliseconds=1))  # ordre strict, indépendant de la résolution d'horloge
    um = Message(tenant_id=u.tenant_id, conversation_id=cid, role="user", content=body.content, created_at=t0)
    am = Message(tenant_id=u.tenant_id, conversation_id=cid, role="assistant", content=answer or "(réponse vide)",
                 sources=sources, created_at=t0 + timedelta(milliseconds=1))
    db.add_all([um, am])
    if c.title == "Nouvelle conversation":
        c.title = body.content[:60]
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.message", resource=cid,
                    detail={"provider": provider, "external": ai.is_external if provider else False,
                            "docs_sent": sorted({h.document_id for h in hits}), "degraded": degraded}))
    db.commit()
    return am
