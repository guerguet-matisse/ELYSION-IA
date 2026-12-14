"""Indexation en arrière-plan : file de tâches en base, un fil de travail dans le processus serveur.

- « Indexer » ne bloque plus la requête : la tâche est mise en file (une seule par source) et suivie dans l'interface.
- Enregistrement intermédiaire tous les N éléments : progression visible, annulation possible, reprise sans perte
  (l'indexation est incrémentale : ce qui est déjà à jour est sauté).
- Réindexation automatique par source (toutes les N heures) ; tâches interrompues par un redémarrage relancées.
Un seul processus serveur (configuration livrée), comme pour le relais des PC."""
import logging
import threading
from dataclasses import dataclass, field
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.models import DataSource, IndexingJob
from app.security.sessions import aware, now

log = logging.getLogger("elysion.jobs")
ACTIVE = ("queued", "running", "cancelling")


class Cancelled(Exception):
    pass


class JobSetupError(Exception):
    """Source mal configurée (coffre absent, mode de déploiement…) : la tâche échoue sans rien toucher."""


@dataclass
class Deps:
    embedder: object = None
    vault: object = None
    graph_factory: object = None
    sql_factory: object = None
    smb_client: object = None  # None : smbclient réel
    ews_factory: object = None  # (source, mot de passe) → client EWS
    extra: dict = field(default_factory=dict)


def enqueue(db: Session, src: DataSource, user_id: str | None = None, trigger: str = "manual") -> tuple[IndexingJob, bool]:
    j = db.scalar(select(IndexingJob).where(IndexingJob.data_source_id == src.id, IndexingJob.status.in_(ACTIVE)))
    if j:
        return j, False
    j = IndexingJob(tenant_id=src.tenant_id, data_source_id=src.id, status="queued", trigger=trigger, requested_by=user_id, stats={})
    db.add(j); db.commit()
    runner.wake()
    return j, True


def progress_hook(db: Session, job: IndexingJob, every: int):
    n = [0]

    def tick(stats: dict):
        n[0] += 1
        if n[0] % every:
            return
        job.stats = {**stats, "in_progress": True}
        db.commit()  # visible dans l'interface ; reprise possible
        if db.scalar(select(IndexingJob.status).where(IndexingJob.id == job.id)) == "cancelling":
            raise Cancelled()
    return tick


def _secret(src: DataSource, deps: Deps) -> str:
    from app.security.vault import VaultError
    if deps.vault is None:
        raise JobSetupError("Coffre de secrets non configuré (ELYSION_VAULT_KEYS)")
    try:
        return deps.vault.decrypt(src.secret_ref or "")
    except VaultError as e:
        raise JobSetupError(str(e)) from e


def execute(db: Session, src: DataSource, s: Settings, deps: Deps, job: IndexingJob | None = None, progress=None) -> IndexingJob:
    """Indexe une source, quel que soit son type. Lève JobSetupError si la source ne peut pas être lue."""
    from app.connectors.sql import Conn, SqlSourceError, make_engine
    from app.services.documents.indexer import embed_pending, index_source, start_job
    from app.services.emails.indexer import index_mail_source
    from app.services.sqldata.indexer import index_sql_source
    max_bytes, emb = s.max_file_mb * 1024 * 1024, deps.embedder
    kind = src.kind
    if kind == "upload":
        raise JobSetupError("Les fichiers joints aux conversations sont indexés à l'envoi")
    if kind == "demo":  # contenu intégré : seulement les embeddings manquants
        job = start_job(db, src, job)
        done, left, err = embed_pending(db, src, emb, s.embed_batch) if emb else (0, 0, "pas d'embeddings")
        job.status, job.stats, job.error, job.finished_at = "done", {"embedded": done, "embed_pending": left}, err, now()
        db.commit()
        return job
    if kind in ("m365", "ews"):
        if kind == "m365" and not s.cloud_allowed():
            raise JobSetupError("Microsoft 365 est un service cloud : mode hybride requis")
        if kind == "ews":
            from app.connectors.exchange import EwsClient, is_cloud
            if is_cloud(src.config["url"]) and not s.cloud_allowed():
                raise JobSetupError("Exchange Online est un service cloud : mode hybride requis")
            client = (deps.ews_factory or (lambda src_, pw: EwsClient(src_.config["url"], src_.config["username"], pw,
                                                                     src_.config.get("auth", "NTLM"), src_.config.get("access", "delegate"))))(src, _secret(src, deps))
        else:
            client = deps.graph_factory(src, _secret(src, deps))
        return index_mail_source(db, src, client, max_bytes, s.mail_max_per_mailbox, emb, s.embed_batch, job=job, progress=progress)
    if kind == "sql":
        try:
            eng = (deps.sql_factory or make_engine)(Conn.from_config(src.config), _secret(src, deps))
        except SqlSourceError as e:
            raise JobSetupError(str(e)) from e
        try:
            return index_sql_source(db, src, eng, int(src.config.get("max_rows", 20000)), emb, s.embed_batch, job=job, progress=progress)
        finally:
            eng.dispose()
    if kind == "smb":
        from app.connectors.smb import SmbScan, SmbTarget
        files = SmbScan(SmbTarget.from_config(src.config), _secret(src, deps), deps.smb_client, s.smb_max_files)
        return index_source(db, src, max_bytes, emb, s.embed_batch, job=job, files=files, progress=progress)
    return index_source(db, src, max_bytes, emb, s.embed_batch, job=job, progress=progress)


def run_job(db: Session, job: IndexingJob, s: Settings, deps: Deps) -> IndexingJob:
    src = db.get(DataSource, job.data_source_id)
    if src is None or not src.is_active:
        job.status, job.error, job.finished_at = "failed", "Source supprimée ou désactivée", now()
        db.commit()
        return job
    try:
        return execute(db, src, s, deps, job=job, progress=progress_hook(db, job, s.index_commit_every))
    except Cancelled:
        db.rollback()
        job = db.get(IndexingJob, job.id)
        job.status, job.finished_at, job.error = "cancelled", now(), "Annulée : rien n'a été supprimé, la prochaine indexation reprendra"
        job.stats = {k: v for k, v in (job.stats or {}).items() if k != "in_progress"}
    except JobSetupError as e:
        db.rollback()
        job = db.get(IndexingJob, job.id)
        job.status, job.error, job.finished_at = "failed", str(e), now()
    except Exception as e:  # noqa: BLE001 — une tâche en erreur ne doit jamais arrêter le fil de travail
        log.exception("indexation %s", job.id)
        db.rollback()
        job = db.get(IndexingJob, job.id)
        job.status, job.error, job.finished_at = "failed", f"Erreur interne ({type(e).__name__})", now()
    db.commit()
    return job


def schedule_due(db: Session) -> int:
    """Réindexation automatique : sources avec « schedule_hours » dont la dernière tâche est assez ancienne."""
    n = 0
    for src in db.scalars(select(DataSource).where(DataSource.is_active)):
        h = int((src.config or {}).get("schedule_hours") or 0)
        if h <= 0 or src.kind in ("upload", "demo"):
            continue
        last = db.scalar(select(IndexingJob).where(IndexingJob.data_source_id == src.id).order_by(IndexingJob.created_at.desc()).limit(1))
        if last and last.status in ACTIVE:
            continue
        ref = (last.finished_at or last.created_at) if last else None
        if ref is None or aware(ref) <= now() - timedelta(hours=h):
            enqueue(db, src, None, "schedule"); n += 1
    return n


def recover(db: Session) -> int:
    """Au démarrage : les tâches interrompues (redémarrage, coupure) sont remises en file."""
    n = 0
    for j in db.scalars(select(IndexingJob).where(IndexingJob.status.in_(("running", "cancelling")))):
        j.status, j.trigger = ("queued", "recovery") if j.status == "running" else ("cancelled", j.trigger)
        n += 1
    db.commit()
    return n


def run_pending(db: Session, s: Settings, deps: Deps, limit: int = 1) -> list[IndexingJob]:
    done = []
    for _ in range(limit):
        j = db.scalar(select(IndexingJob).where(IndexingJob.status == "queued").order_by(IndexingJob.created_at).limit(1))
        if j is None:
            break
        done.append(run_job(db, j, s, deps))
    return done


def default_deps(s: Settings) -> Deps:
    from app.connectors.microsoft365.graph import get_graph_factory
    from app.services.ai.base import AIError
    from app.services.ai.embeddings import build_embedder
    from app.security.vault import get_vault
    try:
        emb = build_embedder(s)
    except AIError:
        emb = None
    return Deps(embedder=emb, vault=get_vault(s), graph_factory=get_graph_factory(s))


class Runner:
    def __init__(self):
        self._wake, self._stop, self._thread = threading.Event(), threading.Event(), None

    def wake(self):
        self._wake.set()

    def start(self, s: Settings):
        if self._thread and self._thread.is_alive():
            return
        from app.database import session as dbs
        if dbs._Session is None:
            dbs.init_engine()
        with dbs._Session() as db:
            n = recover(db)
            if n:
                log.info("%d tâche(s) d'indexation reprise(s)", n)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(s,), name="elysion-indexation", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set(); self._wake.set()

    def _loop(self, s: Settings):
        from app.database import session as dbs
        last_sched = 0.0
        import time
        while not self._stop.is_set():
            try:
                with dbs._Session() as db:
                    if time.monotonic() - last_sched > 60:
                        schedule_due(db); last_sched = time.monotonic()
                    if run_pending(db, s, default_deps(s)):
                        continue  # tâche suivante tout de suite
            except Exception:  # noqa: BLE001
                log.exception("fil d'indexation")
            self._wake.wait(10)
            self._wake.clear()


runner = Runner()
