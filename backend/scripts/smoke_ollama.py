"""Test réel d'Ollama avec la config ELYSION :  python -m scripts.smoke_ollama   (depuis backend/, PYTHONPATH=.)"""
import sys
import time
from app.core.config import Settings
from app.services.ai.base import ChatMessage
from app.services.ai.embeddings import OllamaEmbedder
from app.services.ai.ollama import OllamaProvider, ollama_status

s = Settings()
st = ollama_status(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model)
print("Statut :", st)
if not st["reachable"]:
    sys.exit("Ollama injoignable")
ok = True
if not st["chat_model_available"]:
    print(f"!! modèle de chat absent : {s.ollama_chat_model}"); ok = False
p = OllamaProvider(s.ollama_url, s.ollama_chat_model, s.ollama_timeout, num_ctx=s.llm_context_tokens,
                   num_predict=s.llm_reserve_tokens, keep_alive=s.ollama_keep_alive, think=s.ollama_think)
t = time.time()
try:
    r = p.chat([ChatMessage("system", "Tu es un assistant. Réponds en français."),
                ChatMessage("user", "Combien font 12 x 12 ? Réponds en une phrase.")])
    print(f"Chat OK ({time.time() - t:.1f}s) :", repr(r))
    assert "<think>" not in r.lower() and "</think>" not in r.lower()
except Exception as e:
    print("!! chat KO :", e); ok = False
if st["embed_model_available"]:
    t = time.time()
    try:
        v = OllamaEmbedder(s.ollama_url, s.ollama_embed_model, s.ollama_timeout).embed(["contrat Dupont"])[0]
        print(f"Embeddings OK ({time.time() - t:.1f}s), dimension {len(v)}")
    except Exception as e:
        print("!! embeddings KO :", e); ok = False
else:
    print(f"!! modèle d'embeddings absent : lance  ollama pull {s.ollama_embed_model}"); ok = False
sys.exit(0 if ok else 1)
