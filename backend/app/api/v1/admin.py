from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.services.health import system_health
from app.core.config import Settings, get_settings
from app.models import User
from app.security.acl import require_perm
from app.services.ai.ollama import ollama_status

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/ai/status")
def ai_status(u: User = Depends(require_perm("admin:*")), s: Settings = Depends(get_settings)):
    out = {"provider": s.ai_provider, "embedding_provider": s.embedding_provider, "deployment_mode": s.deployment_mode,
           "allow_external_ai": s.allow_external_ai, "context_tokens": s.llm_context_tokens,
           "reserve_tokens": s.llm_reserve_tokens}
    return {**out, "ollama": ollama_status(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model)}


@router.get("/health")
def health(u: User = Depends(require_perm("admin:*")), db: Session = Depends(get_db), s: Settings = Depends(get_settings)):
    """Santé de l'installation : base, moteur IA, sauvegardes, disque, indexation."""
    return system_health(db, s, u.tenant_id)
