from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ELYSION_", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://elysion:elysion@localhost:5432/elysion"
    secret_key: SecretStr = SecretStr("")
    access_token_minutes: int = 15
    refresh_days: int = 7  # inactivité maximale d'une session
    session_max_days: int = 30  # durée absolue d'une session
    cookie_secure: bool = False  # obligatoire en prod (HTTPS)
    trust_proxy: bool = False  # lire X-Forwarded-For (derrière Nginx)
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_rate_per_min: int = 10
    api_rate_per_min: int = 240
    chat_rate_per_min: int = 20
    password_min_length: int = 10
    vault_keys: str = ""  # clés Fernet séparées par des virgules ; la 1re chiffre, toutes déchiffrent (rotation)
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    graph_login_url: str = "https://login.microsoftonline.com"
    mail_max_per_mailbox: int = 2000
    ldap_url: str = ""  # ldaps://dc.corp.local ; vide = LDAP désactivé
    ldap_tenant: str = ""  # nom du tenant concerné par l'annuaire
    ldap_bind_template: str = "{username}"  # AD : {username}@corp.local ; OpenLDAP : uid={username},ou=people,dc=corp,dc=local
    ldap_base_dn: str = ""
    ldap_user_filter: str = "(|(userPrincipalName={username})(mail={username}))"
    ldap_role_map: dict[str, str] = {}  # {"CN=Compta,OU=Groupes,DC=corp,DC=local": "compta"}
    ldap_starttls: bool = False
    ldap_allow_insecure: bool = False  # dev uniquement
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
    if s.env == "prod" and not s.cookie_secure:
        raise RuntimeError("ELYSION_COOKIE_SECURE doit être true en production")
    return s
