from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.connectors.filesystem.scanner import resolve_root
from app.connectors.microsoft365.graph import get_graph_factory
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import (AuditLog, DataSource, Document, DocumentChunk, Email, EmailAttachment, IndexingJob, User)
from app.schemas.m365 import M365SourceIn, SecretIn
from app.schemas.sources import JobOut, SourceIn, SourceOut
from app.schemas.connectors import EwsSourceIn, EwsTestIn, SmbIn, SmbSourceIn
from app.security import audit
from app.security.acl import require_perm
from app.security.vault import Vault, VaultError, get_vault
from app.services.ai.embeddings import Embedder, get_embedder
from app.services import jobs as jobq
from app.security.sessions import now as _now
from app.connectors.sql import Conn, SqlSourceError, engine_factory

class ScheduleIn(BaseModel):
    hours: int = Field(ge=0, le=168)  # 0 : jamais


router = APIRouter(tags=["sources"])


def get_smb_client():
    """Dépendance (remplacée en test) : None = client SMB réel."""
    return None


def get_ews_factory():
    """Dépendance (remplacée en test) : None = client EWS réel (exchangelib)."""
    return None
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
    if src.kind not in ("m365", "sql", "smb", "ews"):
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


def _smb_cfg(b: SmbIn) -> dict:
    return {"server": b.server, "share": b.share, "path": b.path, "username": b.username, "domain": b.domain,
            "port": b.port, "encrypt": b.encrypt}


@router.post("/data-sources/smb/test")
def smb_test(b: SmbIn, db: Session = Depends(get_db), u: User = Depends(admin), client=Depends(get_smb_client)):
    from app.connectors.filesystem.scanner import SourceUnavailable
    from app.connectors.smb import SmbTarget, probe
    try:
        r = probe(SmbTarget.from_config(_smb_cfg(b)), b.password, client)
    except SourceUnavailable as e:
        raise HTTPException(400, str(e))
    audit.log(db, u.tenant_id, u.id, "source.smb_test", f"{b.server}/{b.share}", detail=r); db.commit()
    return r


@router.post("/data-sources/smb", response_model=SourceOut, status_code=201)
def create_smb(b: SmbSourceIn, db: Session = Depends(get_db), u: User = Depends(admin), vault: Vault | None = Depends(get_vault)):
    from app.connectors.smb import SmbTarget
    try:
        SmbTarget.from_config(_smb_cfg(b)).parts()
    except ValueError as e:
        raise HTTPException(422, str(e))
    v = _need_vault(vault)
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind="smb", secret_ref=v.encrypt(b.password or ""),
                     config={**_smb_cfg(b), "acl": b.acl})
    db.add(src)
    audit.log(db, u.tenant_id, u.id, "source.create", b.name, detail={"kind": "smb", "server": b.server, "share": b.share})
    db.commit()
    return src


def _ews(b, factory):
    from app.connectors.exchange import EwsClient
    if factory:
        return factory(type("S", (), {"config": {"url": b.url, "username": b.username, "auth": b.auth, "access": b.access}})(), b.password)
    return EwsClient(b.url, b.username, b.password, b.auth, b.access)


@router.post("/data-sources/ews/test")
def ews_test(b: EwsTestIn, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings),
             factory=Depends(get_ews_factory)):
    from app.connectors.exchange import is_cloud
    from app.connectors.microsoft365.graph import GraphError
    if is_cloud(b.url):
        _need_cloud(s)
    try:
        r = _ews(b, factory).probe(b.mailbox)
    except GraphError as e:
        raise HTTPException(400, str(e))
    audit.log(db, u.tenant_id, u.id, "source.ews_test", b.mailbox, detail={"ok": True}); db.commit()
    return r


@router.post("/data-sources/ews", response_model=SourceOut, status_code=201)
def create_ews(b: EwsSourceIn, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings),
               vault: Vault | None = Depends(get_vault)):
    from app.connectors.exchange import is_cloud
    if is_cloud(b.url):
        _need_cloud(s)
    v = _need_vault(vault)
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind="ews", secret_ref=v.encrypt(b.password),
                     config={"url": b.url, "username": b.username, "auth": b.auth, "access": b.access,
                             "mailboxes": [m.lower() for m in b.mailboxes], "days": b.days, "extra_acl": b.extra_acl})
    db.add(src)
    audit.log(db, u.tenant_id, u.id, "source.create", b.name, detail={"kind": "ews", "mailboxes": len(b.mailboxes)})
    db.commit()
    return src


@router.post("/data-sources/{sid}/index", response_model=JobOut)
def run_index(sid: str, response: Response, db: Session = Depends(get_db), u: User = Depends(admin), s: Settings = Depends(get_settings),
              emb: Embedder | None = Depends(get_embedder), vault: Vault | None = Depends(get_vault),
              graph_factory=Depends(get_graph_factory), sql_factory=Depends(engine_factory),
              smb_client=Depends(get_smb_client), ews_factory=Depends(get_ews_factory)):
    src = _src(db, u, sid)
    if src.kind == "upload":
        raise HTTPException(400, "Les fichiers joints aux conversations sont indexés à l'envoi")
    if src.kind == "m365":
        _need_cloud(s)  # refus avant toute mise en file : aucun appel sortant
    if src.kind == "ews":
        from app.connectors.exchange import is_cloud
        if is_cloud(src.config.get("url", "")):
            _need_cloud(s)
    if s.index_background:  # gros volumes : la requête rend la main tout de suite
        job, created = jobq.enqueue(db, src, u.id)
        audit.log(db, u.tenant_id, u.id, "index.queued", sid, detail={"job": job.id, "new": created})
        db.commit()
        response.status_code = 202
        return job
    deps = jobq.Deps(emb, vault, graph_factory, sql_factory, smb_client, ews_factory)
    try:
        job = jobq.execute(db, src, s, deps)
    except jobq.JobSetupError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    audit.log(db, u.tenant_id, u.id, "index.run", sid, detail={"status": job.status, **(job.stats or {})})
    db.commit()
    return job


@router.post("/indexing-jobs/{jid}/cancel", response_model=JobOut)
def cancel_job(jid: str, db: Session = Depends(get_db), u: User = Depends(admin)):
    j = db.scalar(select(IndexingJob).where(IndexingJob.id == jid, IndexingJob.tenant_id == u.tenant_id))
    if not j:
        raise HTTPException(404, "Tâche introuvable")
    if j.status == "queued":
        j.status, j.finished_at, j.error = "cancelled", _now(), "Annulée avant démarrage"
    elif j.status == "running":
        j.status = "cancelling"  # le fil de travail s'arrête au prochain point d'enregistrement
    else:
        raise HTTPException(400, "Cette tâche est déjà terminée")
    audit.log(db, u.tenant_id, u.id, "index.cancel", j.data_source_id, detail={"job": j.id})
    db.commit()
    return j


@router.put("/data-sources/{sid}/schedule", response_model=SourceOut)
def set_schedule(sid: str, b: ScheduleIn, db: Session = Depends(get_db), u: User = Depends(admin)):
    src = _src(db, u, sid)
    if src.kind in ("upload", "demo"):
        raise HTTPException(400, "Pas de réindexation automatique pour ce type de source")
    src.config = {**src.config, "schedule_hours": b.hours}
    audit.log(db, u.tenant_id, u.id, "source.schedule", sid, detail={"hours": b.hours})
    db.commit()
    return src


@router.get("/indexing-jobs", response_model=list[JobOut])
def jobs(db: Session = Depends(get_db), u: User = Depends(admin)):
    q = select(IndexingJob).where(IndexingJob.tenant_id == u.tenant_id)
    return db.scalars(q.order_by(IndexingJob.created_at.desc()).limit(50)).all()
