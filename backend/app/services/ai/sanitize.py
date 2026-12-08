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
