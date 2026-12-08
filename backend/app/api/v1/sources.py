from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import resolve_root
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import AuditLog, DataSource, IndexingJob, User
from app.schemas.sources import JobOut, SourceIn, SourceOut
from app.security.acl import require_perm
from app.services.ai.embeddings import Embedder, get_embedder
from app.services.documents.indexer import index_source

router = APIRouter(tags=["sources"])
admin = require_perm("admin:*")


def _src(db: Session, u: User, sid: str) -> DataSource:
    s = db.scalar(select(DataSource).where(DataSource.id == sid, DataSource.tenant_id == u.tenant_id))
    if not s:
        raise HTTPException(404, "Source introuvable")
    return s


@router.post("/data-sources", response_model=SourceOut, status_code=201)
def create(b: SourceIn, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings)):
    if b.kind != "filesystem":
        raise HTTPException(400, "Connecteur non disponible")
    try:
        root = resolve_root(b.root, s.fs_allowed_roots)
    except ValueError as e:
        raise HTTPException(400, str(e))
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind=b.kind, config={"root": str(root), "acl": b.acl, "allow_external": b.allow_external})
    db.add(src)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="source.create", resource=b.name))
    db.commit()
    return src


@router.get("/data-sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db), u: User = Depends(admin)):
    return db.scalars(select(DataSource).where(DataSource.tenant_id == u.tenant_id)).all()


@router.post("/data-sources/{sid}/index", response_model=JobOut)
def run_index(sid: str, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings),
              emb: Embedder | None = Depends(get_embedder)):
    src = _src(db, u, sid)
    job = index_source(db, src, s.max_file_mb * 1024 * 1024, emb, s.embed_batch)
    db.add(AuditLog(tenant_id=u.tenant_id, user_id=u.id, action="index.run", resource=sid,
                    detail={"status": job.status, **job.stats}))
    db.commit()
    return job


@router.get("/indexing-jobs", response_model=list[JobOut])
def jobs(db: Session = Depends(get_db), u: User = Depends(admin)):
    q = select(IndexingJob).where(IndexingJob.tenant_id == u.tenant_id)
    return db.scalars(q.order_by(IndexingJob.created_at.desc()).limit(50)).all()
