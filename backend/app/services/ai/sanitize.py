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


class ReasoningFilter:
    """Version « au fil de l'eau » de strip_reasoning : retient le texte tant qu'on ne sait pas s'il s'agit de
    raisonnement, retire les blocs <think>…</think>, puis laisse passer la réponse sans délai."""
    DECIDE = 80

    def __init__(self):
        self.buf, self.state = "", "start"  # start | think | pass

    def feed(self, s: str) -> str:
        from app.services.ai.base import AIError
        self.buf += s
        out = ""
        while True:
            if self.state == "pass":
                out, self.buf = out + self.buf, ""
                return out
            if self.state == "think":
                i = self.buf.lower().find("</think>")
                if i < 0:
                    self.buf = self.buf[-16:]  # le raisonnement n'est jamais conservé ni transmis
                    return out
                self.buf, self.state = self.buf[i + 8:], "start"
                continue
            b = self.buf.lstrip()
            low = b.lower()
            if low.startswith("<think>"):
                self.buf, self.state = b[7:], "think"
                continue
            j = low.find("</think>")
            if j >= 0:  # gabarit qui ouvre <think> lui-même : tout ce qui précède est du raisonnement
                self.buf = b[j + 8:]
                continue
            if low and "<think>".startswith(low):
                return out  # début possible d'une balise : on attend
            if len(b) < self.DECIDE:
                return out
            if looks_like_reasoning(b):
                raise AIError("Le modèle a renvoyé son raisonnement au lieu d'une réponse (vérifiez le gabarit du Modelfile)")
            self.buf, self.state = b, "pass"

    def close(self) -> str:
        from app.services.ai.base import AIError
        if self.state == "think":
            raise AIError("Réponse vide (le modèle n'a produit que du raisonnement)")
        if self.state == "start":
            b = self.buf.strip()
            self.buf, self.state = "", "pass"
            if b and looks_like_reasoning(b):
                raise AIError("Le modèle a renvoyé son raisonnement au lieu d'une réponse (vérifiez le gabarit du Modelfile)")
            return b
        return ""
