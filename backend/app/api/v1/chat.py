import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from fastapi.responses import StreamingResponse
from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Conversation, DocumentChunk, Message, MessageFeedback, User
from app.schemas.chat import ConversationOut, FeedbackIn, FileOut, MessageIn, MessageOut
from app.security.acl import require_perm
from app.security.ratelimit import enforce
from app.core.config import Settings, get_settings
from app.services.ai.base import AIError, ChatMessage, ChatProvider, stream_chat
from app.services.ai.sanitize import strip_reasoning
from app.services.ai.embeddings import Embedder, get_embedder
from app.services.rag.budget import PromptTooLong, fit_prompt
from app.services.rag.answer import NO_RESULT, SYSTEM_RAG, build_context, finalize, provider_filter
from app.services.search.rerank import get_reranker
from app.services.documents.extract import ExtractionError
from app.services.documents.uploads import MAX_BYTES, add_file, conversation_files, remove_files
from app.services.search.retrieval import Hit, hybrid_search
from app.services.search.text import is_small_talk
from app.services.ai.registry import get_provider
from app.connectors.sql import engine_factory
from app.security.vault import get_vault
from app.services.sqldata.analytics import SqlAnswerError, SqlDoc, allowed_tables, run_question, wants_numbers
from app.services.agent.hub import hub
from app.services.search.rerank import rerank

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
CITE_HINT = "\n\n(Réponds à partir des sources ci-dessus et cite chaque information avec son numéro, par exemple [1].)"  # rappel : les petits modèles oublient la consigne système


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
    ms = db.scalars(select(Message).where(Message.conversation_id == cid, Message.tenant_id == u.tenant_id)
                    .order_by(Message.created_at, Message.id)).all()
    fb = dict(db.execute(select(MessageFeedback.message_id, MessageFeedback.rating).where(
        MessageFeedback.user_id == u.id, MessageFeedback.message_id.in_([m.id for m in ms]))).all()) if ms else {}
    return [MessageOut(id=m.id, role=m.role, content=m.content, sources=m.sources or [], created_at=m.created_at,
                       feedback=fb.get(m.id)) for m in ms]


@router.put("/{cid}/messages/{mid}/feedback", status_code=204)
def feedback(cid: str, mid: str, b: FeedbackIn, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    """Avis sur une réponse de l'assistant (uniquement dans ses propres conversations)."""
    _conv(db, u, cid)
    m = db.scalar(select(Message).where(Message.id == mid, Message.conversation_id == cid, Message.role == "assistant"))
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Réponse introuvable")
    f = db.scalar(select(MessageFeedback).where(MessageFeedback.message_id == mid, MessageFeedback.user_id == u.id))
    if b.rating == 0:
        if f:
            db.delete(f)
    else:
        f = f or MessageFeedback(tenant_id=u.tenant_id, message_id=mid, user_id=u.id, rating=b.rating)
        f.rating, f.comment = b.rating, b.comment.strip()
        db.add(f)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.feedback", resource=mid, detail={"rating": b.rating}))
    db.commit()


@router.delete("/{cid}", status_code=204)
def delete(cid: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    c = _conv(db, u, cid)
    remove_files(db, conversation_files(db, u, cid))  # les fichiers joints disparaissent avec la conversation
    db.delete(c); db.commit()


@router.get("/{cid}/files", response_model=list[FileOut])
def list_files(cid: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    _conv(db, u, cid)
    return [_fout(d) for d in conversation_files(db, u, cid)]


@router.post("/{cid}/files", response_model=FileOut, status_code=201)
async def upload_file(cid: str, file: UploadFile, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use")),
                      emb: Embedder | None = Depends(get_embedder), s: Settings = Depends(get_settings)):
    _conv(db, u, cid)
    enforce(f"upload:{u.id}", 20)
    data = await file.read(MAX_BYTES + 1)
    try:
        d = await run_in_threadpool(add_file, db, u, cid, file.filename or "fichier", data, emb, s.embed_batch)  # OCR : long
    except ExtractionError as e:
        raise HTTPException(422, str(e))
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.upload", resource=cid,
                    detail={"file": d.meta.get("filename"), "size": d.meta.get("size"), "chunks": d.meta.get("chunks")}))
    db.commit()
    return _fout(d)


@router.delete("/{cid}/files/{fid}", status_code=204)
def delete_file(cid: str, fid: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    _conv(db, u, cid)
    docs = [d for d in conversation_files(db, u, cid) if d.id == fid]
    if not docs:
        raise HTTPException(404, "Fichier introuvable")
    remove_files(db, docs); db.commit()


def _fout(d) -> "FileOut":
    m = d.meta or {}
    return FileOut(id=d.id, filename=m.get("filename", d.title), size=m.get("size", 0), chunks=m.get("chunks", 0),
                   ocr=m.get("ocr", False), created_at=d.created_at)


@dataclass
class Turn:
    cid: str
    title_from: str | None
    content: str
    prev_t: datetime | None
    msgs: list | None = None  # None : pas d'appel au modèle (réponse immédiate)
    immediate: str | None = None
    hits: list = field(default_factory=list)
    docs: dict = field(default_factory=dict)
    degraded: bool = False
    general: bool = False
    provider: str | None = None


def _sql(t: "Turn", body: MessageIn, db: Session, u: User, ai: ChatProvider, sqlf, vault) -> str | None:
    """Question chiffrée sur une base SQL. Les tables proposées au modèle sont déjà filtrées par les droits ;
    avec un fournisseur IA externe, seules les sources explicitement autorisées sont utilisées (schéma compris)."""
    allowed = [a for a in allowed_tables(db, u) if not ai.is_external or a.source.config.get("allow_external")]
    if not allowed:
        return "aucune table de données ne vous est accessible"
    try:
        doc, res, used = run_question(db, u, body.content, ai, sqlf, vault, allowed)
    except SqlAnswerError as e:
        db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="data.query_refused", resource=t.cid, detail={"reason": str(e)[:300]}))
        return str(e)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="data.query", resource=doc.data_source_id,
                    detail={"tables": sorted(used), "sql": doc.extra["sql"][:2000], "rows": doc.extra["row_count"]}))
    t.docs[doc.id] = doc
    t.hits.insert(0, Hit(doc.id, doc.id, 0, res))
    return None


def _local(t: "Turn", body: MessageIn, db: Session, u: User, s: Settings, rr) -> None:
    """Fichiers personnels : la question part UNIQUEMENT vers les PC de l'utilisateur qui la pose ; les passages
    reçus servent à cette réponse et ne sont pas conservés (les sources enregistrées n'en gardent ni le texte)."""
    from app.api.v1.devices import online_devices
    devs = {d.id: d for d in online_devices(db, u)}
    if not devs:
        return
    got = hub.ask(list(devs), body.content, 8, s.local_search_timeout)
    hits, n = [], 0
    for did, results in got.items():
        for r in results:
            n += 1
            doc = SqlDoc(id=f"local:{did}:{hashlib.sha256(r['path'].encode()).hexdigest()[:12]}", title=r["title"],
                         path=f"{devs[did].name} — {r['path']}", data_source_id="local",
                         extra={"kind": "local", "device": devs[did].name, "excerpt": ""})
            t.docs[doc.id] = doc
            hits.append(Hit(f"{doc.id}:{len(hits)}", doc.id, 0, r["excerpt"][:1500], score=r.get("score", 0.0)))
    hits.sort(key=lambda h: -h.score)
    hits, _ = rerank(rr, body.content, hits, s.local_top_k) if rr else (hits[: s.local_top_k], False)
    t.hits += hits[: s.local_top_k]
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="local.search", resource=t.cid,
                    detail={"devices": len(devs), "answered": len(got), "results": n, "used": len(hits[: s.local_top_k])}))


def _prepare(cid: str, body: MessageIn, db: Session, u: User, ai: ChatProvider, emb, s: Settings, rr=None,
             sqlf=None, vault=None) -> Turn:
    """Tout ce qui précède l'appel au modèle : droits, recherche (ACL avant lecture), budget de contexte."""
    c = _conv(db, u, cid)
    hist = db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.created_at.desc(),
                      Message.id.desc()).limit(HISTORY)).all()[::-1]
    t = Turn(cid, body.content if c.title == "Nouvelle conversation" else None, body.content, hist[-1].created_at if hist else None)
    small = is_small_talk(body.content)
    use_docs = body.use_documents and not small
    files = [] if small else conversation_files(db, u, cid)
    if files:  # fichiers joints : toujours consultés, quel que soit le mode, et placés en tête
        fh, t.degraded, t.docs = hybrid_search(db, u, body.content, emb, s.rag_top_k, -1.0, conversation_id=cid,
                                               only={d.id for d in files})
        if not fh:  # question générique (« résume ce fichier ») : début du ou des fichiers
            ids = {d.id: d for d in files}
            fh = [Hit(c.id, c.document_id, c.position, c.content) for c in db.scalars(
                select(DocumentChunk).where(DocumentChunk.document_id.in_(ids)).order_by(DocumentChunk.position).limit(s.rag_top_k))]
            t.docs.update(ids)
        t.hits = sorted(fh, key=lambda h: (h.document_id, h.position))
        use_docs = True
    if body.local and use_docs and body.use_documents and body.data != "only" and not ai.is_external:
        _local(t, body, db, u, s, rr)  # fournisseur externe : jamais de fichier personnel envoyé
    sql_err = None
    if not small and sqlf is not None and (body.data == "only" or (body.data == "auto" and body.use_documents and wants_numbers(body.content))):
        sql_err = _sql(t, body, db, u, ai, sqlf, vault)
        use_docs = use_docs or not sql_err
    if body.data == "only":
        if sql_err:
            t.immediate = f"Je n’ai pas pu répondre à partir des données : {sql_err}."
            return t
    elif use_docs and body.use_documents:
        ch, deg, cdocs = hybrid_search(db, u, body.content, emb, s.rag_top_k, s.rag_min_cosine, rr,
                                       s.rerank_candidates, s.rerank_min_score, conversation_id=cid)
        seen = {h.chunk_id for h in t.hits}
        t.hits += [h for h in ch if h.chunk_id not in seen][: max(0, s.rag_top_k - len(t.hits) // 2)]
        t.docs.update(cdocs); t.degraded = t.degraded or deg
    if use_docs:
        t.hits = provider_filter(db, t.hits, t.docs, ai.is_external)
    if use_docs and not t.hits and body.general_fallback:  # mode « Auto » : réponse générale, sans aucun document
        use_docs, t.general = False, True
    if use_docs and not t.hits:  # rien de pertinent et autorisé : le modèle n'est pas appelé
        t.immediate = NO_RESULT + (" (recherche sémantique indisponible)" if t.degraded else "")
        return t
    system = SYSTEM_RAG if use_docs else (SYSTEM_GENERAL if t.general or not body.use_documents else SYSTEM)
    try:
        hist, t.hits = fit_prompt(system, hist, body.content + (CITE_HINT if use_docs else ""), t.hits, t.docs, s.llm_context_tokens, s.llm_reserve_tokens)
    except PromptTooLong as e:
        raise HTTPException(413, f"Message trop long pour le modèle (maximum environ {e.max_chars} caractères)")
    last = body.content if not t.hits else (build_context(t.hits, t.docs) + "\n\nQuestion : " + body.content + CITE_HINT)
    t.msgs = [ChatMessage("system", system)] + [ChatMessage(m.role, m.content) for m in hist] + [ChatMessage("user", last)]
    t.provider = ai.name
    return t


def _ai_error(db: Session, u: User, cid: str, e: AIError) -> str:
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="chat.error", resource=cid, detail={"err": str(e)}))
    db.commit()
    return f"Moteur IA indisponible : {e}"


def _finish(t: Turn, raw: str | None, db: Session, tenant_id: str, user_id: str, external: bool, streamed: bool = False) -> Message:
    """Après la réponse : citations, enregistrement (ordre strict), audit."""
    sources: list = []
    answer = t.immediate if raw is None else raw
    if raw is not None and t.hits:
        answer, sources = finalize(answer, t.hits, t.docs)
    if raw is not None and t.general:
        answer = GENERAL_NOTE + answer
    t0 = datetime.now(timezone.utc)
    if t.prev_t is not None:
        prev = t.prev_t.replace(tzinfo=timezone.utc) if t.prev_t.tzinfo is None else t.prev_t
        t0 = max(t0, prev + timedelta(milliseconds=1))  # ordre strict, indépendant de la résolution d'horloge
    um = Message(tenant_id=tenant_id, conversation_id=t.cid, role="user", content=t.content, created_at=t0)
    am = Message(tenant_id=tenant_id, conversation_id=t.cid, role="assistant", content=answer or "(réponse vide)",
                 sources=sources, created_at=t0 + timedelta(milliseconds=1))
    db.add_all([um, am])
    if t.title_from:
        c = db.get(Conversation, t.cid)
        if c and c.title == "Nouvelle conversation":
            c.title = t.title_from[:60]
    db.add(AuditLog(tenant_id=tenant_id, user_id=user_id, action="chat.message", resource=t.cid,
                    detail={"provider": t.provider, "external": external if t.provider else False,
                            "docs_sent": sorted({h.document_id for h in t.hits}) if t.msgs else [], "degraded": t.degraded,
                            "streamed": streamed}))
    db.commit()
    return am


@router.post("/{cid}/messages", response_model=MessageOut)
def send(cid: str, body: MessageIn, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use")),
         ai: ChatProvider = Depends(get_provider), emb: Embedder | None = Depends(get_embedder),
         s: Settings = Depends(get_settings), rr=Depends(get_reranker), sqlf=Depends(engine_factory), vault=Depends(get_vault)):
    enforce(f"chat:{u.id}", s.chat_rate_per_min)  # le LLM local est la ressource rare
    t = _prepare(cid, body, db, u, ai, emb, s, rr, sqlf, vault)
    raw = None
    if t.msgs is not None:
        try:
            raw = ai.chat(t.msgs)
        except AIError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, _ai_error(db, u, cid, e))
    return _finish(t, raw, db, u.tenant_id, u.id, ai.is_external)


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/{cid}/messages/stream")
def send_stream(cid: str, body: MessageIn, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use")),
                ai: ChatProvider = Depends(get_provider), emb: Embedder | None = Depends(get_embedder),
                s: Settings = Depends(get_settings), rr=Depends(get_reranker), sqlf=Depends(engine_factory), vault=Depends(get_vault)):
    """Même traitement que /messages, mais la réponse arrive au fil de l'eau (Server-Sent Events).
    Événements : « delta » (texte), « done » (message final enregistré, citations nettoyées), « error »."""
    enforce(f"chat:{u.id}", s.chat_rate_per_min)
    t = _prepare(cid, body, db, u, ai, emb, s, rr, sqlf, vault)  # droits / limites / 404 / 413 : erreurs HTTP normales, avant le flux
    bind, tenant_id, user_id = db.get_bind(), u.tenant_id, u.id

    def gen():
        raw = None
        with Session(bind, expire_on_commit=False) as db2:  # session propre au flux (la requête peut être terminée)
            if t.msgs is not None:
                parts: list[str] = []
                try:
                    for piece in stream_chat(ai, t.msgs):
                        parts.append(piece)
                        yield _sse("delta", {"t": piece})
                    raw = strip_reasoning("".join(parts))  # version finale, identique au mode non diffusé
                    if not raw:
                        raise AIError("Réponse vide")
                except AIError as e:
                    db2.add(AuditLog(tenant_id=tenant_id, user_id=user_id, action="chat.error", resource=cid, detail={"err": str(e)}))
                    db2.commit()
                    yield _sse("error", {"detail": f"Moteur IA indisponible : {e}"})
                    return
            am = _finish(t, raw, db2, tenant_id, user_id, ai.is_external, streamed=True)
            yield _sse("done", MessageOut.model_validate(am, from_attributes=True).model_dump(mode="json"))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})  # Nginx : pas de mise en tampon
