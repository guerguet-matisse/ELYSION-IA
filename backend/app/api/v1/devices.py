import hashlib
import secrets
from datetime import timedelta
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import Device, Tenant, User
from app.schemas.devices import AgentPairIn, DeviceOut, PairingIn, ResultsIn, StatsIn
from app.security import audit
from app.security.acl import require_perm
from app.security.ratelimit import client_ip, enforce
from app.security.sessions import aware, now
from app.services.agent.hub import hub

router = APIRouter(tags=["agent"])
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sans caractères ambigus (0/O, 1/I/L)
PAIR_TTL = timedelta(minutes=10)
MAX_DEVICES = 5


def _h(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def _out(d: Device, owner: str | None = None) -> DeviceOut:
    return DeviceOut(id=d.id, name=d.name, os=d.os, paired_at=d.paired_at, last_seen_at=d.last_seen_at,
                     online=bool(d.token_hash) and hub.online(d.id), stats=d.stats or {}, owner=owner)


def online_devices(db: Session, u: User) -> list[Device]:
    q = select(Device).where(Device.user_id == u.id, Device.tenant_id == u.tenant_id, Device.token_hash.is_not(None), Device.revoked_at.is_(None))
    return [d for d in db.scalars(q) if hub.online(d.id)]


# ---------- côté utilisateur (application web) ----------
def cert_fingerprint(s: Settings) -> str | None:
    """Empreinte SHA-256 du certificat TLS du serveur (même calcul que l'agent), pour vérifier un certificat auto-signé."""
    import hashlib
    from pathlib import Path
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    paths = [Path(s.tls_cert_file)] if s.tls_cert_file else [Path("certs/server.crt"), Path("../certs/server.crt")]
    for p in paths:
        try:
            der = x509.load_pem_x509_certificate(p.read_bytes()).public_bytes(Encoding.DER)
        except (OSError, ValueError):
            continue
        return hashlib.sha256(der).hexdigest().upper()
    return None


@router.post("/devices/pairing")
def pairing_code(b: PairingIn, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use")),
                 s: Settings = Depends(get_settings)):
    """Code à usage unique, valable 10 minutes, à saisir dans l'agent du PC."""
    mine = db.scalars(select(Device).where(Device.user_id == u.id, Device.revoked_at.is_(None))).all()
    for d in mine:  # codes non utilisés : remplacés
        if not d.token_hash:
            db.delete(d)
    if sum(1 for d in mine if d.token_hash) >= MAX_DEVICES:
        raise HTTPException(400, f"{MAX_DEVICES} PC au maximum : retirez-en un d'abord")
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    d = Device(tenant_id=u.tenant_id, user_id=u.id, name=b.name.strip(), pair_code_hash=_h(code), pair_expires_at=now() + PAIR_TTL)
    db.add(d); db.flush()
    audit.log(db, u.tenant_id, u.id, "device.pairing_code", d.id)
    db.commit()
    return {"code": f"{code[:4]}-{code[4:]}", "expires_at": d.pair_expires_at, "cert_sha256": cert_fingerprint(s)}


@router.get("/devices", response_model=list[DeviceOut])
def my_devices(db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    q = select(Device).where(Device.user_id == u.id, Device.token_hash.is_not(None), Device.revoked_at.is_(None))
    return [_out(d) for d in db.scalars(q.order_by(Device.paired_at))]


@router.get("/devices/status")
def my_status(db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    return {"online": len(online_devices(db, u))}


def _revoke(db: Session, d: Device, actor: User):
    d.revoked_at, d.token_hash, d.pair_code_hash = now(), None, None
    hub.drop(d.id)
    audit.log(db, actor.tenant_id, actor.id, "device.revoke", d.id, detail={"owner": d.user_id})
    db.commit()


@router.delete("/devices/{did}", status_code=204)
def revoke_mine(did: str, db: Session = Depends(get_db), u: User = Depends(require_perm("chat:use"))):
    d = db.scalar(select(Device).where(Device.id == did, Device.user_id == u.id, Device.revoked_at.is_(None)))
    if not d:
        raise HTTPException(404, "PC introuvable")
    _revoke(db, d, u)


# ---------- administration : liste et retrait, jamais de contenu ----------
@router.get("/admin/devices", response_model=list[DeviceOut])
def all_devices(db: Session = Depends(get_db), u: User = Depends(require_perm("admin:*"))):
    q = (select(Device, User.email).join(User, User.id == Device.user_id)
         .where(Device.tenant_id == u.tenant_id, Device.token_hash.is_not(None), Device.revoked_at.is_(None)))
    return [_out(d, email) for d, email in db.execute(q.order_by(User.email))]


@router.delete("/admin/devices/{did}", status_code=204)
def revoke_any(did: str, db: Session = Depends(get_db), u: User = Depends(require_perm("admin:*"))):
    d = db.scalar(select(Device).where(Device.id == did, Device.tenant_id == u.tenant_id, Device.revoked_at.is_(None)))
    if not d:
        raise HTTPException(404, "PC introuvable")
    _revoke(db, d, u)


# ---------- côté agent ----------
@router.post("/agent/pair")
def agent_pair(b: AgentPairIn, req: Request, db: Session = Depends(get_db), s: Settings = Depends(get_settings)):
    enforce(f"pair:{client_ip(req, s.trust_proxy)}", 10)  # 8 caractères, 10 min, 10 essais/min : force brute irréaliste
    code = b.code.upper().replace("-", "").replace(" ", "")
    d = db.scalar(select(Device).where(Device.pair_code_hash == _h(code), Device.revoked_at.is_(None)))
    if not d or d.token_hash or not d.pair_expires_at or aware(d.pair_expires_at) < now():
        raise HTTPException(400, "Code invalide ou expiré : générez-en un nouveau dans ELYSION (Paramètres → Mes PC)")
    u = db.get(User, d.user_id)
    t = db.get(Tenant, d.tenant_id)
    if not u or not u.is_active or not t or not t.is_active:
        raise HTTPException(400, "Compte désactivé")
    token = secrets.token_urlsafe(32)
    d.token_hash, d.pair_code_hash, d.pair_expires_at = _h(token), None, None  # code à usage unique
    d.name, d.os, d.paired_at, d.last_seen_at = (d.name or b.name.strip())[:100], b.os[:20], now(), now()
    audit.log(db, d.tenant_id, u.id, "device.paired", d.id, client_ip(req, s.trust_proxy), {"name": d.name, "os": d.os})
    db.commit()
    return {"device_id": d.id, "token": token, "user": u.email, "tenant": t.name}


def current_device(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> Device:
    scheme, _, tok = (authorization or "").partition(" ")
    if scheme.lower() != "device" or not tok:
        raise HTTPException(401, "Appareil non associé")
    d = db.scalar(select(Device).where(Device.token_hash == _h(tok.strip())))
    if not d or d.revoked_at:
        raise HTTPException(401, "Appareil retiré : associez-le de nouveau")
    u = db.get(User, d.user_id)
    if not u or not u.is_active:
        raise HTTPException(401, "Compte désactivé")
    if not d.last_seen_at or (now() - aware(d.last_seen_at)).total_seconds() > 60:
        d.last_seen_at = now(); db.commit()
    db.expunge(d)
    return d


@router.get("/agent/poll")
async def agent_poll(d: Device = Depends(current_device), wait: int = 25):
    """Attente longue : renvoie les demandes de recherche de son propriétaire (ou rien après ~25 s)."""
    return {"requests": await hub.poll(d.id, max(1, min(wait, 25)))}


@router.post("/agent/results/{rid}", status_code=204)
def agent_results(rid: str, b: ResultsIn, d: Device = Depends(current_device)):
    if not hub.deliver(d.id, rid, [r.model_dump() for r in b.results]):
        raise HTTPException(404, "Demande inconnue ou expirée")


@router.post("/agent/stats", status_code=204)
def agent_stats(b: StatsIn, d: Device = Depends(current_device), db: Session = Depends(get_db)):
    row = db.get(Device, d.id)
    row.stats = b.model_dump()  # des compteurs uniquement : jamais de nom de fichier
    db.commit()
