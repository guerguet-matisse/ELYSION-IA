from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import resolve_root
from app.connectors.microsoft365.graph import get_graph_factory
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import (AuditLog, DataSource, Document, DocumentChunk, Email, EmailAttachment, IndexingJob, User)
from app.schemas.m365 import M365SourceIn, SecretIn
from app.schemas.sources import JobOut, SourceIn, SourceOut
from app.security import audit
from app.security.acl import require_perm
from app.security.vault import Vault, VaultError, get_vault
from app.services.ai.embeddings import Embedder, get_embedder
from app.services.documents.indexer import index_source
from app.services.emails.indexer import index_mail_source
from app.connectors.sql import Conn, SqlSourceError, engine_factory
from app.services.sqldata.indexer import index_sql_source

router = APIRouter(tags=["sources"])
admin = require_perm("admin:*")


def _src(db: Session, u: User, sid: str) -> DataSource:
    s = db.scalar(select(DataSource).where(DataSource.id == sid, DataSource.tenant_id == u.tenant_id))
    if not s:
        raise HTTPException(404, "Source introuvable")
    return s


def _need_cloud(s: Settings):
    if not s.cloud_allowed():
        raise HTTPException(403, "Connecteur cloud désactivé en mode on-premise : "
                                 "ELYSION_DEPLOYMENT_MODE=hybrid ou ELYSION_ALLOW_CLOUD_CONNECTORS=true")


def _need_vault(vault: Vault | None) -> Vault:
    if vault is None:
        raise HTTPException(400, "Coffre de secrets non configuré : définissez ELYSION_VAULT_KEYS (python -m app.cli gen-vault-key)")
    return vault


@router.post("/data-sources", response_model=SourceOut, status_code=201)
def create(b: SourceIn, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings)):
    if b.kind != "filesystem":
        raise HTTPException(400, "Connecteur non disponible")
    try:
        root = resolve_root(b.root, s.fs_allowed_roots)
    except ValueError as e:
        raise HTTPException(400, str(e))
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind=b.kind,
                     config={"root": str(root), "acl": b.acl, "allow_external": b.allow_external})
    db.add(src)
    audit.log(db, u.tenant_id, u.id, "source.create", b.name)
    db.commit()
    return src


@router.post("/data-sources/m365", response_model=SourceOut, status_code=201)
def create_m365(b: M365SourceIn, db: Session = Depends(get_db), u: User = Depends(admin),
                vault: Vault | None = Depends(get_vault), s: Settings = Depends(get_settings)):
    _need_cloud(s)
    v = _need_vault(vault)
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind="m365", secret_ref=v.encrypt(b.client_secret),
                     config={"azure_tenant_id": b.azure_tenant_id, "client_id": b.client_id, "mailboxes": b.mailboxes,
                             "days": b.days, "extra_acl": b.extra_acl, "allow_external": b.allow_external})
    db.add(src)
    audit.log(db, u.tenant_id, u.id, "source.create", b.name, detail={"kind": "m365", "mailboxes": len(b.mailboxes)})
    db.commit()
    return src


@router.put("/data-sources/{sid}/secret", status_code=204)
def set_secret(sid: str, b: SecretIn, db: Session = Depends(get_db), u: User = Depends(admin),
               vault: Vault | None = Depends(get_vault)):
    src = _src(db, u, sid)
    if src.kind not in ("m365", "sql"):
        raise HTTPException(400, "Cette source n'utilise pas de secret")
    src.secret_ref = _need_vault(vault).encrypt(b.client_secret)
    audit.log(db, u.tenant_id, u.id, "source.secret_update", src.name)  # jamais la valeur
    db.commit()


@router.get("/data-sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db), u: User = Depends(admin)):
    return db.scalars(select(DataSource).where(DataSource.tenant_id == u.tenant_id, DataSource.kind != "upload")).all()


@router.delete("/data-sources/{sid}", status_code=204)
def delete_source(sid: str, db: Session = Depends(get_db), u: User = Depends(admin)):
    src = _src(db, u, sid)
    doc_ids = select(Document.id).where(Document.data_source_id == sid)
    mail_ids = select(Email.id).where(Email.data_source_id == sid)
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id.in_(doc_ids)))
    db.execute(delete(EmailAttachment).where(EmailAttachment.email_id.in_(mail_ids)))
    for model in (Email, Document, IndexingJob):
        db.execute(delete(model).where(model.data_source_id == sid))
    audit.log(db, u.tenant_id, u.id, "source.delete", src.name)
    db.delete(src)  # le secret chiffré disparaît avec la source
    db.commit()


@router.post("/data-sources/{sid}/index", response_model=JobOut)
def run_index(sid: str, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings),
              emb: Embedder | None = Depends(get_embedder), vault: Vault | None = Depends(get_vault),
              graph_factory=Depends(get_graph_factory), sql_factory=Depends(engine_factory)):
    src = _src(db, u, sid)
    max_bytes = s.max_file_mb * 1024 * 1024
    if src.kind == "upload":
        raise HTTPException(400, "Les fichiers joints aux conversations sont indexés à l'envoi")
    if src.kind == "demo":  # contenu intégré : on complète seulement les embeddings manquants
        from app.services.documents.indexer import embed_pending
        from app.security.sessions import now as _now
        job = IndexingJob(tenant_id=u.tenant_id, data_source_id=src.id, status="done", started_at=_now())
        done, left, err = embed_pending(db, src, emb, s.embed_batch) if emb else (0, 0, "pas d'embeddings")
        job.stats, job.error, job.finished_at = {"embedded": done, "embed_pending": left}, err, _now()
        db.add(job); db.commit()
        return job
    if src.kind == "m365":
        _need_cloud(s)
        try:
            secret = _need_vault(vault).decrypt(src.secret_ref or "")
        except VaultError as e:
            raise HTTPException(400, str(e))
        job = index_mail_source(db, src, graph_factory(src, secret), max_bytes, s.mail_max_per_mailbox, emb, s.embed_batch)
    elif src.kind == "sql":
        try:
            eng = sql_factory(Conn.from_config(src.config), _need_vault(vault).decrypt(src.secret_ref or ""))
        except (VaultError, SqlSourceError) as e:
            raise HTTPException(400, str(e))
        try:
            job = index_sql_source(db, src, eng, int(src.config.get("max_rows", 20000)), emb, s.embed_batch)
        finally:
            eng.dispose()
    else:
        job = index_source(db, src, max_bytes, emb, s.embed_batch)
    audit.log(db, u.tenant_id, u.id, "index.run", sid, detail={"status": job.status, **job.stats})
    db.commit()
    return job


@router.get("/indexing-jobs", response_model=list[JobOut])
def jobs(db: Session = Depends(get_db), u: User = Depends(admin)):
    q = select(IndexingJob).where(IndexingJob.tenant_id == u.tenant_id)
    return db.scalars(q.order_by(IndexingJob.created_at.desc()).limit(50)).all()
