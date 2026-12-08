from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ELYSION_", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://elysion:elysion@localhost:5432/elysion"
    secret_key: SecretStr = SecretStr("")
    access_token_minutes: int = 30
    deployment_mode: str = "onprem"  # onprem | hybrid
    allow_external_ai: bool = False
    ollama_url: str = "http://localhost:11434"
    embedding_dim: int = 1024
    ollama_chat_model: str = "qwen3-4b-elysion"
    ollama_timeout: float = 120.0
    ollama_keep_alive: str = "30m"  # garde le modèle en VRAM entre deux requêtes
    ollama_think: bool = False  # Qwen3 : désactive le mode raisonnement (inutile et coûteux en contexte 4k)
    llm_context_tokens: int = 4096  # taille de contexte du modèle (doit correspondre à la config Ollama)
    llm_reserve_tokens: int = 1024  # réservé à la réponse (num_predict)
    openai_base_url: str = ""
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = ""
    fs_allowed_roots: list[str] = []  # racines autorisées pour le connecteur dossier
    max_file_mb: int = 50
    ollama_embed_model: str = "bge-m3"
    embedding_provider: str = "ollama"  # ollama | openai_compat
    openai_embed_model: str = ""
    embed_batch: int = 16
    rag_top_k: int = 6
    rag_min_cosine: float = 0.45
    ai_provider: str = "ollama"  # ollama | openai_compat
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.secret_key.get_secret_value():
        raise RuntimeError("ELYSION_SECRET_KEY manquant")
    if len(s.secret_key.get_secret_value()) < 32:
        raise RuntimeError("ELYSION_SECRET_KEY trop court (>=32)")
    return s
