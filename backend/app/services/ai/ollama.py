import json
import httpx
from app.services.ai.base import AIError, ChatMessage
from app.services.ai.sanitize import ReasoningFilter, looks_like_reasoning, strip_reasoning


class OllamaProvider:
    name = "ollama"
    is_external = False

    def __init__(self, url: str, model: str, timeout: float = 120.0, transport: httpx.BaseTransport | None = None,
                 num_ctx: int = 4096, num_predict: int = 1024, keep_alive: str = "30m", think: bool | None = False):
        self.model, self.num_ctx, self.num_predict = model, num_ctx, num_predict
        self.keep_alive, self.think = keep_alive, think
        self._c = httpx.Client(base_url=url, timeout=timeout, transport=transport)

    def _payload(self, messages: list[ChatMessage], think: bool | None) -> dict:
        p = {"model": self.model, "stream": False, "keep_alive": self.keep_alive,
             "options": {"num_ctx": self.num_ctx, "num_predict": self.num_predict},
             "messages": [{"role": m.role, "content": m.content} for m in messages]}
        if think is not True and "qwen3" in self.model.lower() and p["messages"] and p["messages"][-1]["role"] == "user":
            # commutateur officiel de Qwen3 : fonctionne même si le gabarit du Modelfile ignore le paramètre « think »
            p["messages"][-1]["content"] += " /no_think"
        if think is not None:
            p["think"] = think
        return p

    def chat(self, messages: list[ChatMessage]) -> str:
        try:
            r = self._c.post("/api/chat", json=self._payload(messages, self.think))
            if r.status_code == 400 and self.think is not None and "think" in r.text.lower():
                self.think = None  # modèle/version sans paramètre « think » : on ne le renvoie plus
                r = self._c.post("/api/chat", json=self._payload(messages, None))
            r.raise_for_status()
            raw = r.json()["message"]["content"]  # message.thinking (raisonnement séparé) est ignoré
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise AIError(f"Ollama indisponible ou réponse invalide: {type(e).__name__}") from e
        out = strip_reasoning(raw)
        if looks_like_reasoning(out):
            raise AIError("Le modèle a renvoyé son raisonnement au lieu d'une réponse (vérifiez le gabarit du Modelfile)")
        if not out:
            raise AIError("Réponse vide (le modèle n'a produit que du raisonnement ou rien)")
        return out


    def stream(self, messages: list[ChatMessage]):
        """Réponse diffusée morceau par morceau, raisonnement filtré au passage."""
        filt = ReasoningFilter()
        for attempt in range(2):
            try:
                with self._c.stream("POST", "/api/chat", json={**self._payload(messages, self.think), "stream": True}) as r:
                    if r.status_code == 400 and self.think is not None and attempt == 0:
                        r.read()
                        if "think" in r.text.lower():
                            self.think = None  # modèle/version sans paramètre « think »
                            continue
                    r.raise_for_status()
                    for line in r.iter_lines():
                        if not line.strip():
                            continue
                        d = json.loads(line)
                        if d.get("error"):
                            raise AIError(f"Ollama : {d['error']}")
                        out = filt.feed((d.get("message") or {}).get("content") or "")
                        if out:
                            yield out
                        if d.get("done"):
                            break
            except (httpx.HTTPError, ValueError) as e:
                raise AIError(f"Ollama indisponible ou réponse invalide: {type(e).__name__}") from e
            tail = filt.close()
            if tail:
                yield tail
            return

def ollama_status(url: str, chat_model: str, embed_model: str, timeout: float = 5.0,
                  transport: httpx.BaseTransport | None = None) -> dict:
    try:
        r = httpx.Client(base_url=url, timeout=timeout, transport=transport).get("/api/tags")
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return {"reachable": False, "error": type(e).__name__}
    has = lambda m: m in names or f"{m}:latest" in names
    return {"reachable": True, "models": sorted(names), "chat_model": chat_model,
            "chat_model_available": has(chat_model), "embed_model": embed_model,
            "embed_model_available": has(embed_model)}
