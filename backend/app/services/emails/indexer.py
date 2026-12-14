import hashlib
import os
import tempfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import SUPPORTED
from app.connectors.microsoft365.graph import GraphAuthError, GraphClient, GraphError
from app.models import DataSource, Document, DocumentChunk, Email, EmailAttachment, IndexingJob
from app.security.sessions import aware, now
from app.services.documents.chunk import chunk_text
from app.services.documents.extract import ExtractionError, extract_text
from app.services.documents.indexer import embed_pending


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__(); self.out: list[str] = []; self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"): self._skip += 1
        if tag in ("br", "p", "div", "tr", "li"): self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip: self._skip -= 1

    def handle_data(self, d):
        if not self._skip: self.out.append(d)


def body_text(body: dict | None) -> str:
    body = body or {}
    c = body.get("content") or ""
    if str(body.get("contentType", "")).lower() == "html":
        p = _Strip(); p.feed(c); c = "".join(p.out)
    return "\n".join(l.rstrip() for l in c.replace("\r", "").split("\n") if l.strip())


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def _addr(x) -> tuple[str, str]:
    e = (x or {}).get("emailAddress", {})
    return (e.get("address") or "").lower(), e.get("name") or ""


def _people(lst, kind: str) -> list[dict]:
    return [{"address": a, "name": n, "kind": kind} for a, n in (_addr(x) for x in lst or []) if a]


def _same(a: datetime | None, b: datetime | None) -> bool:
    return a is not None and b is not None and aware(a) == aware(b)


def _wipe_chunks(db: Session, doc_id: str):
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc_id))


class _Ctx:
    def __init__(self, db, src, graph, max_bytes, stats):
        self.db, self.src, self.graph, self.max_bytes, self.stats = db, src, graph, max_bytes, stats
        self.docs = {d.source_uid: d for d in db.scalars(select(Document).where(Document.data_source_id == src.id))}
        self.emails = {e.source_uid: e for e in db.scalars(select(Email).where(Email.data_source_id == src.id))}

    def children(self, uid: str) -> list[Document]:
        return [d for k, d in self.docs.items() if k.startswith(uid + "|att|")]

    def remove_message(self, uid: str):
        e = self.emails.pop(uid, None)
        for d in self.children(uid):
            _wipe_chunks(self.db, d.id); self.db.delete(d); self.docs.pop(d.source_uid)
        if e:
            self.db.execute(delete(EmailAttachment).where(EmailAttachment.email_id == e.id)); self.db.delete(e)
        d = self.docs.pop(uid, None)
        if d:
            _wipe_chunks(self.db, d.id); self.db.delete(d)
        self.db.flush()


def _store(c: _Ctx, mb: str, uid: str, m: dict, acl: list[str]):
    db = c.db
    sender, sname = _addr(m.get("from"))
    to, cc = _people(m.get("toRecipients"), "to"), _people(m.get("ccRecipients"), "cc")
    subject = (m.get("subject") or "").strip() or "(sans objet)"
    recv, lm = _dt(m.get("receivedDateTime")), _dt(m.get("lastModifiedDateTime"))
    body = body_text(m.get("body"))
    fmt = lambda ps: ", ".join(f"{p['name']} <{p['address']}>" if p["name"] else p["address"] for p in ps)
    head = [f"De: {sname} <{sender}>" if sname else f"De: {sender}", f"À: {fmt(to)}"] + ([f"Cc: {fmt(cc)}"] if cc else []) + \
           [f"Date: {recv:%d/%m/%Y %H:%M}" if recv else "Date: ?", f"Objet: {subject}", "", body]
    chunks = chunk_text("\n".join(head))
    tag = f"[E-mail] {subject} — {sender} — {recv:%d/%m/%Y}" if recv else f"[E-mail] {subject} — {sender}"
    chunks = [ch if i == 0 else f"{tag}\n{ch}" for i, ch in enumerate(chunks)]  # chaque morceau garde son contexte
    path = f"mail://{mb}/{recv:%Y-%m-%d}/{subject[:80]}" if recv else f"mail://{mb}/{subject[:80]}"
    d = c.docs.get(uid)
    if d is None:
        d = Document(tenant_id=c.src.tenant_id, data_source_id=c.src.id, source_uid=uid); db.add(d); c.docs[uid] = d
    d.path, d.title, d.mime_type, d.acl, d.source_modified_at = path, subject[:500], "message/rfc822", acl, lm
    d.content_hash = hashlib.sha256("\n".join(head).encode()).hexdigest()
    d.meta, d.index_state = {"kind": "email", "from": sender, "subject": subject, "mailbox": mb, "chunks": len(chunks),
                             "date": recv.isoformat() if recv else None}, "indexed"
    e = c.emails.get(uid)
    if e is None:
        e = Email(tenant_id=c.src.tenant_id, data_source_id=c.src.id, source_uid=uid); db.add(e); c.emails[uid] = e
    e.mailbox_owner, e.sender, e.recipients, e.subject, e.body = mb, sender, to + cc, subject, body
    e.sent_at, e.thread_id, e.acl, e.index_state = recv, m.get("conversationId"), acl, "indexed"
    db.flush()
    _wipe_chunks(db, d.id)
    db.add_all(DocumentChunk(tenant_id=c.src.tenant_id, document_id=d.id, position=i, content=t) for i, t in enumerate(chunks))
    for ch in c.children(uid):  # pièces jointes : reconstruites à chaque modification du message
        _wipe_chunks(db, ch.id); db.delete(ch); c.docs.pop(ch.source_uid)
    db.execute(delete(EmailAttachment).where(EmailAttachment.email_id == e.id))
    db.flush()
    if m.get("hasAttachments"):
        _attachments(c, mb, m["id"], uid, e, d, acl, lm)


def _attachments(c: _Ctx, mb: str, mid: str, uid: str, e: Email, parent: Document, acl: list[str], lm):
    db = c.db
    for a in c.graph.list_attachments(mb, mid):
        if "fileAttachment" not in str(a.get("@odata.type", "fileAttachment")) or a.get("isInline"):
            continue
        name, size, ext = a.get("name") or "pièce-jointe", int(a.get("size") or 0), Path(a.get("name") or "").suffix.lower()
        row = EmailAttachment(tenant_id=c.src.tenant_id, email_id=e.id, filename=name, mime_type=a.get("contentType") or "", size=size)
        db.add(row)
        if ext not in SUPPORTED:
            continue
        auid = f"{uid}|att|{a['id']}"
        ad = Document(tenant_id=c.src.tenant_id, data_source_id=c.src.id, source_uid=auid, path=f"{parent.path}/{name}",
                      title=name[:500], mime_type=a.get("contentType") or "", acl=acl, source_modified_at=lm)
        db.add(ad); c.docs[auid] = ad
        tmp = None
        try:
            if size > c.max_bytes:
                raise ExtractionError("Pièce jointe trop volumineuse")
            raw = c.graph.get_attachment_bytes(mb, mid, a["id"])
            fd, tmp = tempfile.mkstemp(suffix=ext); os.write(fd, raw); os.close(fd)
            chunks = chunk_text(extract_text(Path(tmp)))
            db.flush()
            db.add_all(DocumentChunk(tenant_id=c.src.tenant_id, document_id=ad.id, position=i,
                                     content=t if i else f"[Pièce jointe {name}] {parent.title}\n{t}") for i, t in enumerate(chunks))
            ad.index_state, ad.meta = "indexed", {"kind": "email_attachment", "email_uid": uid, "filename": name, "chunks": len(chunks)}
            c.stats["attachments"] += 1
        except GraphAuthError:
            raise
        except (ExtractionError, GraphError) as ex:
            ad.index_state, ad.meta = "error", {"kind": "email_attachment", "email_uid": uid, "filename": name, "error": str(ex)}
            c.stats["errors"] += 1
        finally:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)
        db.flush()
        row.document_id = ad.id


def _sync_mailbox(c: _Ctx, mb: str, since: datetime, limit: int, extra: list[str]) -> bool:
    """→ True si la liste est complète (permet de supprimer les messages disparus)."""
    acl = [f"mail:{mb.lower()}"] + extra
    seen: set[str] = set()
    n = 0
    for m in c.graph.list_messages(mb, since, limit):
        if getattr(c, "progress", None):
            c.progress(c.stats)
        n += 1
        if m.get("isDraft"):
            continue
        uid = f"{mb.lower()}|{m['id']}"
        seen.add(uid); c.stats["scanned"] += 1
        d = c.docs.get(uid)
        if d and d.index_state == "indexed" and _same(d.source_modified_at, _dt(m.get("lastModifiedDateTime"))):
            if d.acl != acl:  # permissions resynchronisées sans retélécharger le message
                for x in [d, *c.children(uid)]: x.acl = acl
                if uid in c.emails: c.emails[uid].acl = acl
            c.stats["unchanged"] += 1
            continue
        _store(c, mb, uid, c.graph.get_message(mb, m["id"]), acl)
        c.stats["indexed"] += 1
    complete = n < limit
    if complete:  # disparus de la boîte, mais seulement dans la fenêtre observée
        for uid, e in list(c.emails.items()):
            if uid.startswith(mb.lower() + "|") and uid not in seen and e.sent_at and aware(e.sent_at) >= since:
                c.remove_message(uid); c.stats["deleted"] += 1
    return complete


def index_mail_source(db: Session, src: DataSource, graph: GraphClient, max_bytes: int, limit: int,
                      embedder=None, batch: int = 16, job: IndexingJob | None = None, progress=None) -> IndexingJob:
    """Microsoft 365 (Graph) ou Exchange sur site (EWS) : même client, mêmes règles."""
    from app.services.documents.indexer import start_job
    job = start_job(db, src, job)
    stats = {"scanned": 0, "indexed": 0, "unchanged": 0, "errors": 0, "deleted": 0, "attachments": 0, "mailbox_errors": 0}
    since = now() - timedelta(days=int(src.config.get("days", 90)))
    extra, problems = list(src.config.get("extra_acl") or []), []
    c = _Ctx(db, src, graph, max_bytes, stats)
    c.progress = progress
    try:
        graph.token()  # échoue tout de suite si les identifiants Azure sont invalides
        for mb in src.config["mailboxes"]:
            try:
                if not _sync_mailbox(c, mb, since, limit, extra):
                    problems.append(f"{mb}: limite de {limit} messages atteinte, suppressions ignorées")
            except GraphAuthError:
                raise
            except GraphError as e:
                stats["mailbox_errors"] += 1; problems.append(f"{mb}: {e}")
            db.flush()
        job.status = "done"
    except GraphError as e:  # identifiants refusés OU Azure injoignable : rien n'est modifié ni supprimé
        db.rollback()
        job = db.get(IndexingJob, job.id); job.status = "failed"; job.error = str(e)
    if job.status == "done":
        job.error = "; ".join(problems) or None
        db.commit()
        if embedder is not None:
            done, left, err = embed_pending(db, src, embedder, batch)
            stats.update(embedded=done, embed_pending=left)
            job = db.get(IndexingJob, job.id)
            if err:
                job.error = "; ".join(filter(None, [job.error, f"Embeddings incomplets : {err}"]))
    job.stats, job.finished_at = (stats if job.status == "done" else {}), now()
    db.commit()
    return job
