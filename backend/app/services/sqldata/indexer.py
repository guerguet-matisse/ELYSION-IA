"""Indexation des lignes des tables choisies : chaque ligne devient une « fiche » consultable par la recherche,
avec les droits (ACL) de sa table. Seules les colonnes autorisées sont lues."""
import hashlib
from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import column, delete, select, table
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.connectors.sql import SqlSourceError, clean_error, read_only, split_name
from app.models import DataSource, Document, DocumentChunk, IndexingJob
from app.services.ai.embeddings import Embedder
from app.services.documents.chunk import chunk_text
from app.services.documents.indexer import embed_pending

MAX_CELL = 2000


def fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "[binaire]"
    return str(v)[:MAX_CELL]


def table_select(t: dict):
    sch, name = split_name(t["name"])
    cols = t["columns"]
    q = select(*[column(c) for c in cols]).select_from(table(name, *[column(c) for c in cols], schema=sch))
    return q.order_by(column(t["key"]))


def row_text(t: dict, row: dict) -> str:
    lines = [f"{t['label']}"]
    if t.get("description"):
        lines.append(t["description"])
    lines += [f"{c} : {fmt(row[c])}" for c in t["columns"] if fmt(row[c]) != ""]
    return "\n".join(lines)


def index_sql_source(db: Session, src: DataSource, engine, max_rows: int, embedder: Embedder | None = None,
                     batch: int = 16, job: IndexingJob | None = None, progress=None) -> IndexingJob:
    from app.services.documents.indexer import start_job
    now = lambda: datetime.now(timezone.utc)
    job = start_job(db, src, job)
    stats = {"scanned": 0, "indexed": 0, "unchanged": 0, "errors": 0, "deleted": 0, "truncated_tables": 0}
    existing = {d.source_uid: d for d in db.scalars(select(Document).where(Document.data_source_id == src.id))}
    seen: set[str] = set()
    try:
        with engine.connect() as conn:
            read_only(conn)
            for t in [t for t in src.config.get("tables", []) if t.get("index") and t.get("key")]:
                n = 0
                for row in conn.execute(table_select(t)).mappings():  # lecture en flux
                    n += 1
                    if n > max_rows:
                        stats["truncated_tables"] += 1
                        break
                    stats["scanned"] += 1
                    if progress:
                        progress(stats)
                    uid = f"{t['alias']}:{fmt(row[t['key']])}"[:500]
                    seen.add(uid)
                    body = row_text(t, row)
                    h = hashlib.sha256((body + "|" + ",".join(t["acl"])).encode()).hexdigest()
                    d = existing.get(uid)
                    if d and d.content_hash == h and d.index_state == "indexed":
                        stats["unchanged"] += 1
                        continue
                    if d is None:
                        d = Document(tenant_id=src.tenant_id, data_source_id=src.id, source_uid=uid)
                        db.add(d); existing[uid] = d
                    title_v = fmt(row.get(t.get("title_column"))) if t.get("title_column") else ""
                    d.title = f"{t['label']} · {title_v or fmt(row[t['key']])}"[:500]
                    d.path = f"sql://{src.name}/{t['label']}/{fmt(row[t['key']])}"[:1000]
                    d.mime_type, d.acl = "text/x-sql-row", list(t["acl"])
                    db.flush()
                    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
                    chunks = chunk_text(body)
                    db.add_all(DocumentChunk(tenant_id=src.tenant_id, document_id=d.id, position=i, content=c) for i, c in enumerate(chunks))
                    d.content_hash, d.index_state = h, "indexed"
                    d.meta = {"kind": "sql_row", "table": t["label"], "alias": t["alias"], "chunks": len(chunks)}
                    stats["indexed"] += 1
                    if stats["indexed"] % 500 == 0:
                        db.flush()
            conn.rollback()
        for uid, d in existing.items():  # lignes supprimées, tables retirées ou devenues non indexées
            if uid not in seen and d.id:
                db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == d.id))
                db.delete(d); stats["deleted"] += 1
        job.status = "done"
    except (SqlSourceError, SQLAlchemyError, OSError) as e:  # base injoignable / table renommée : ne rien supprimer
        db.rollback()
        job = db.get(IndexingJob, job.id)
        job.status, job.error = "failed", clean_error(e)
    if job.status == "done" and embedder is not None:
        db.commit()
        done, left, err = embed_pending(db, src, embedder, batch)
        stats.update(embedded=done, embed_pending=left)
        job = db.get(IndexingJob, job.id)
        if err:
            job.error = f"Embeddings incomplets : {err}"
    job.stats, job.finished_at = stats if job.status == "done" else {}, now()
    db.commit()
    return job
