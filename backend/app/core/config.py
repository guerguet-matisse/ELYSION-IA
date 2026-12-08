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
    ollama_chat_model: str = "qwen2.5:7b"
    ollama_timeout: float = 120.0
    openai_base_url: str = ""
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = ""
    fs_allowed_roots: list[str] = []  # racines autorisées pour le connecteur dossier
    max_file_mb: int = 50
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
