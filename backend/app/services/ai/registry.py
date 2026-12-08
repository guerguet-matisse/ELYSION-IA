from app.core.config import Settings, get_settings
from app.services.ai.base import AIError, ChatProvider
from app.services.ai.ollama import OllamaProvider
from app.services.ai.openai_compat import OpenAICompatProvider


def build_provider(s: Settings) -> ChatProvider:
    if s.ai_provider == "ollama":
        return OllamaProvider(s.ollama_url, s.ollama_chat_model, s.ollama_timeout, num_ctx=s.llm_context_tokens,
                              num_predict=s.llm_reserve_tokens, keep_alive=s.ollama_keep_alive, think=s.ollama_think)
    if s.ai_provider == "openai_compat":
        if not s.allow_external_ai:
            raise AIError("Fournisseur externe désactivé (ELYSION_ALLOW_EXTERNAL_AI=false)")
        if not (s.openai_base_url and s.openai_model):
            raise AIError("Fournisseur externe non configuré")
        return OpenAICompatProvider(s.openai_base_url, s.openai_api_key.get_secret_value(), s.openai_model,
                                    s.ollama_timeout)
    raise AIError(f"Fournisseur inconnu: {s.ai_provider}")


def get_provider() -> ChatProvider:
    """Dépendance FastAPI (surchargeable en test)."""
    return build_provider(get_settings())
