import hashlib
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import SourceUnavailable, scan
from app.models import DataSource, Document, DocumentChunk, IndexingJob
from app.services.documents.chunk import chunk_text
from app.services.ai.base import AIError
from app.services.ai.embeddings import Embedder
from app.services.documents.extract import ExtractionError, extract_text

MIME = {".txt": "text/plain", ".csv": "text/csv", ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".tif": "image/tiff", ".tiff": "image/tiff", ".bmp": "image/bmp"}


def _now():
    return datetime.now(timezone.utc)


def embed_pending(db: Session, src: DataSource, embedder: Embedder, batch: int = 16):
    """Calcule les embeddings manquants de la source. → (faits, restants, erreur|None)."""
    q = (select(DocumentChunk).join(Document, Document.id == DocumentChunk.document_id)
         .where(Document.data_source_id == src.id, DocumentChunk.embedding.is_(None))
         .order_by(DocumentChunk.document_id, DocumentChunk.position))
    chunks = db.scalars(q).all()
    done = 0
    try:
        for i in range(0, len(chunks), batch):
            part = chunks[i:i + batch]
            for c, v in zip(part, embedder.embed([c.content for c in part])):
                c.embedding = v
            db.commit()
            done += len(part)
    except AIError as e:
        db.rollback()
        return done, len(chunks) - done, str(e)
    return done, 0, None


def index_source(db: Session, src: DataSource, max_bytes: int, embedder: Embedder | None = None,
                 batch: int = 16) -> IndexingJob:
    job = IndexingJob(tenant_id=src.tenant_id, data_source_id=src.id, status="running", started_at=_now())
    db.add(job); db.commit()
    stats = {"scanned": 0, "indexed": 0, "unchanged": 0, "errors": 0, "deleted": 0}
    acl = list(src.config.get("acl") or [])
    existing = {d.source_uid: d for d in db.scalars(select(Document).where(Document.data_source_id == src.id))}
    seen: set[str] = set()
    try:
        for f in scan(Path(src.config["root"])):
            stats["scanned"] += 1
            seen.add(f.uid)
            d = existing.get(f.uid)
            if d is None:
                d = Document(tenant_id=src.tenant_id, data_source_id=src.id, source_uid=f.uid)
                db.add(d)
            d.path, d.title, d.mime_type = f.uid, Path(f.uid).stem, MIME.get(f.path.suffix.lower(), "")
            d.acl, d.source_modified_at = acl, f.modified  # ACL resynchronisées à chaque passage
            try:
                if f.size > max_bytes:
                    raise ExtractionError("Fichier trop volumineux")
                h = hashlib.sha256(f.path.read_bytes()).hexdigest()
                if d.id and d.content_hash == h and d.index_state == "indexed":
                    stats["unchanged"] += 1
                    continue
                chunks = chunk_text(extract_text(f.path))
                if d.id:
                    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
                db.flush()
                db.add_all(DocumentChunk(tenant_id=src.tenant_id, document_id=d.id, position=i, content=c)
                           for i, c in enumerate(chunks))
                d.content_hash, d.index_state, d.meta = h, "indexed", {"chunks": len(chunks)}
                stats["indexed"] += 1
            except (ExtractionError, OSError) as e:
                if d.id:
                    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
                d.index_state, d.meta, d.content_hash = "error", {"error": str(e)}, None
                stats["errors"] += 1
            db.flush()
        for uid, d in existing.items():  # documents disparus de la source
            if uid not in seen:
                db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
                db.delete(d); stats["deleted"] += 1
        job.status = "done"
    except SourceUnavailable as e:  # source injoignable : ne rien supprimer
        db.rollback()
        job = db.get(IndexingJob, job.id)
        job.status, job.error = "failed", str(e)
    if job.status == "done" and embedder is not None:
        db.commit()
        done, left, err = embed_pending(db, src, embedder, batch)
        stats.update(embedded=done, embed_pending=left)
        job = db.get(IndexingJob, job.id)
        if err:
            job.error = f"Embeddings incomplets : {err}"
    job.stats, job.finished_at = stats if job.status == "done" else {}, _now()
    db.commit()
    return job
