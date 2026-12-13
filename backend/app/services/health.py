"""État de santé de l'installation (page Administration, « python -m app.cli health », supervision externe).
Niveaux : ok < warn < error ; « off » = non configuré (compté comme warn pour les sauvegardes)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.models import IndexingJob
from app.services.ai.ollama import ollama_status

RANK = {"ok": 0, "off": 1, "warn": 1, "error": 2}


def _age(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso)
    return (now - (t if t.tzinfo else t.replace(tzinfo=timezone.utc))).total_seconds() / 3600


def _gb(n) -> str:
    return f"{n / 1e9:.1f} Go"


def backup_check(s: Settings, now: datetime) -> tuple[dict, dict | None]:
    if not s.backup_status_file:
        return {"id": "backups", "label": "Sauvegardes", "level": "off",
                "detail": "Service de sauvegarde non configuré (installation Docker : service « backup »)."}, None
    try:
        st = json.loads(Path(s.backup_status_file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"id": "backups", "label": "Sauvegardes", "level": "error", "detail": "Aucune sauvegarde effectuée pour l’instant."}, None
    except (OSError, ValueError) as e:
        return {"id": "backups", "label": "Sauvegardes", "level": "error", "detail": f"État illisible ({type(e).__name__})."}, None
    age = _age(st.get("last_success"), now)
    err = st.get("last_error")
    if age is None:
        lvl, msg = "error", "Aucune sauvegarde réussie." + (f" Dernière erreur : {err}" if err else "")
    elif err and (_age(st.get("last_attempt"), now) or 0) < age:
        lvl, msg = "error", f"Dernière tentative en échec : {err} (dernière réussite il y a {age:.0f} h)."
    elif age > s.backup_max_age_hours:
        lvl, msg = "warn" if age < 3 * 24 else "error", f"Dernière sauvegarde réussie il y a {age:.0f} h (en retard)."
    else:
        lvl, msg = "ok", f"Dernière sauvegarde il y a {age:.0f} h — {st.get('count', '?')} conservée(s), chiffrées."
    return {"id": "backups", "label": "Sauvegardes", "level": lvl, "detail": msg}, st


def disk_check(s: Settings, st: dict | None) -> dict | None:
    if not st or not st.get("disk_total"):
        return None
    free, total = st["disk_free"], st["disk_total"]
    pct = 100 * free / total
    lvl = "error" if free < s.disk_min_free_gb * 1e9 / 2 or pct < 5 else ("warn" if free < s.disk_min_free_gb * 1e9 or pct < 10 else "ok")
    return {"id": "disk", "label": "Espace disque (sauvegardes)", "level": lvl, "detail": f"{_gb(free)} libres sur {_gb(total)} ({pct:.0f} %)."}


def system_health(db: Session, s: Settings, tenant_id: str | None = None, now: datetime | None = None, ollama_transport=None) -> dict:
    now = now or datetime.now(timezone.utc)
    checks = []
    try:
        db.execute(text("select 1"))
        checks.append({"id": "database", "label": "Base de données", "level": "ok", "detail": "Connectée."})
    except Exception as e:
        checks.append({"id": "database", "label": "Base de données", "level": "error", "detail": f"Inaccessible ({type(e).__name__})."})
    if s.ai_provider == "ollama":
        o = ollama_status(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model, transport=ollama_transport)
        if not o["reachable"]:
            checks.append({"id": "ai", "label": "Moteur IA", "level": "error", "detail": "Ollama injoignable : les questions échouent."})
        elif not o["chat_model_available"]:
            checks.append({"id": "ai", "label": "Moteur IA", "level": "error", "detail": f"Modèle {s.ollama_chat_model} absent."})
        elif not o["embed_model_available"]:
            checks.append({"id": "ai", "label": "Moteur IA", "level": "warn", "detail": f"{s.ollama_embed_model} absent : recherche par mots-clés seulement."})
        else:
            checks.append({"id": "ai", "label": "Moteur IA", "level": "ok", "detail": f"{s.ollama_chat_model} prêt."})
    else:
        checks.append({"id": "ai", "label": "Moteur IA", "level": "ok", "detail": f"Fournisseur {s.ai_provider}."})
    b, st = backup_check(s, now)
    checks.append(b)
    if d := disk_check(s, st):
        checks.append(d)
    if tenant_id:
        failed = db.scalar(select(func.count()).select_from(IndexingJob).where(
            IndexingJob.tenant_id == tenant_id, IndexingJob.status == "failed", IndexingJob.created_at >= now - timedelta(days=7))) or 0
        checks.append({"id": "indexing", "label": "Indexation", "level": "warn" if failed else "ok",
                       "detail": f"{failed} indexation(s) échouée(s) sur 7 jours." if failed else "Aucune erreur sur 7 jours."})
    worst = max((c["level"] for c in checks), key=RANK.get)
    backup = {k: st.get(k) for k in ("last_success", "last_file", "last_size", "count", "keep", "schedule", "last_error")} if st else None
    return {"status": "error" if worst == "error" else ("warn" if RANK[worst] else "ok"), "checks": checks, "backup": backup,
            "checked_at": now.isoformat()}
