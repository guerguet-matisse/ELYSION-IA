import re

_BLOCK = re.compile(r"<think>.*?</think>", re.S | re.I)
_CLOSE = re.compile(r"</think>", re.I)


def strip_reasoning(text: str) -> str:
    """Ne garde que la réponse finale d'un modèle à raisonnement (Qwen3, DeepSeek-R1...)."""
    t = _BLOCK.sub("", text or "")
    if _CLOSE.search(t):  # ouverture implicite (gabarit de chat Qwen3) : on garde ce qui suit la dernière fermeture
        t = _CLOSE.split(t)[-1]
    i = t.lower().find("<think>")
    if i != -1:  # raisonnement non terminé (coupé par la limite de sortie) : rien d'exploitable après
        t = t[:i]
    return t.strip()


_META = re.compile(r"^\s*(okay|ok,|alright|hmm|let me|let's|first,? i|i need to|the user|we need|so,? the user|wait,)", re.I)


def looks_like_reasoning(text: str) -> bool:
    """Raisonnement brut sans balises (gabarit Ollama personnalisé qui ignore « think ») : on ne doit pas le montrer."""
    t = (text or "").strip()
    return bool(_META.match(t)) or (t.lower().count("the user") >= 2 and t.lower().count("wait") >= 1)
