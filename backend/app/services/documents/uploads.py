"""Fichiers joints à une conversation : extraits, découpés et indexés comme des documents, mais privés à leur auteur
et visibles uniquement dans la conversation où ils ont été déposés."""
import hashlib
import os
import tempfile
import uuid
from pathlib import Path
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import SUPPORTED
from app.models import DataSource, Document, DocumentChunk, User
from app.services.documents.chunk import chunk_text
from app.services.documents.extract import ExtractionError, extract_text
from app.services.documents.indexer import MIME, embed_pending

MAX_BYTES = 10 * 1024 * 1024
MAX_PER_CONVERSATION = 10


def upload_source(db: Session, tenant_id: str) -> DataSource:
    src = db.scalar(select(DataSource).where(DataSource.tenant_id == tenant_id, DataSource.kind == "upload"))
    if src is None:
        src = DataSource(tenant_id=tenant_id, name="Fichiers joints aux conversations", kind="upload", config={})
        db.add(src); db.flush()
    return src


def conversation_files(db: Session, u: User, cid: str) -> list[Document]:
    src = db.scalar(select(DataSource).where(DataSource.tenant_id == u.tenant_id, DataSource.kind == "upload"))
    if src is None:
        return []
    rows = db.scalars(select(Document).where(Document.data_source_id == src.id).order_by(Document.created_at))
    return [d for d in rows if (d.meta or {}).get("conversation_id") == cid and d.acl == [f"user:{u.id}"]]


def add_file(db: Session, u: User, cid: str, filename: str, data: bytes, embedder=None, batch: int = 16) -> Document:
    name = Path(filename or "fichier").name[:200]
    ext = Path(name).suffix.lower()
    if ext not in SUPPORTED:
        raise ExtractionError(f"Format non pris en charge : {ext or 'inconnu'} (PDF, Word, Excel, PowerPoint, TXT, CSV, images)")
    if len(data) > MAX_BYTES:
        raise ExtractionError("Fichier trop volumineux (10 Mo maximum)")
    if len(conversation_files(db, u, cid)) >= MAX_PER_CONVERSATION:
        raise ExtractionError(f"{MAX_PER_CONVERSATION} fichiers maximum par conversation")
    fd, tmp = tempfile.mkstemp(suffix=ext)
    try:
        os.write(fd, data); os.close(fd)
        text = extract_text(Path(tmp))
        chunks = chunk_text(text)
    finally:
        os.path.exists(tmp) and os.unlink(tmp)
    src = upload_source(db, u.tenant_id)
    d = Document(tenant_id=u.tenant_id, data_source_id=src.id, source_uid=f"{cid}|{uuid.uuid4()}", path=f"(joint) {name}",
                 title=Path(name).stem, mime_type=MIME.get(ext, ""), acl=[f"user:{u.id}"], index_state="indexed",
                 content_hash=hashlib.sha256(data).hexdigest(),
                 meta={"kind": "upload", "conversation_id": cid, "filename": name, "size": len(data), "chunks": len(chunks),
                       "ocr": text.startswith("[Texte reconnu par OCR]")})
    db.add(d); db.flush()
    db.add_all(DocumentChunk(tenant_id=u.tenant_id, document_id=d.id, position=i, content=c) for i, c in enumerate(chunks))
    db.commit()
    if embedder is not None:
        embed_pending(db, src, embedder, batch)  # sans embeddings : le fichier reste utilisable (recherche par mots)
    return d


def remove_files(db: Session, docs: list[Document]) -> None:
    for d in docs:
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
        db.delete(d)
