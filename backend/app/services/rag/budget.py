import math
from dataclasses import replace
from app.services.rag.answer import source_block

CHARS_PER_TOKEN = 3.0  # estimation prudente pour le français (évite la troncature silencieuse d'Ollama)


class PromptTooLong(Exception):
    def __init__(self, max_chars: int):
        self.max_chars = max_chars


def est(s: str) -> int:
    return math.ceil(len(s) / CHARS_PER_TOKEN) + 6


def fit_prompt(system: str, hist, question: str, hits, docs, ctx: int, reserve: int):
    """Fait tenir système + historique + sources + question dans la fenêtre du modèle.
    Priorité : système > question > sources (75 % du reste) > historique récent. → (historique, sources)."""
    budget = ctx - reserve - 64
    fixed = est(system) + est(question) + (est("Sources :") + est("Question : ") if hits else 0)
    if fixed > budget - 200:
        raise PromptTooLong(max(0, int((budget - est(system) - 200) * CHARS_PER_TOKEN)))
    left = budget - fixed
    src_budget = int(left * 0.75) if hist else left
    kept, used = [], 0
    for h in hits:
        c = est(source_block(len(kept) + 1, h, docs))
        if used + c <= src_budget:
            kept.append(h); used += c
        elif not kept:  # contexte minuscule : on garde la meilleure source, tronquée
            n = int((src_budget - 40) * CHARS_PER_TOKEN)
            if n > 200:
                kept.append(replace(h, content=h.content[:n])); used = src_budget
            break
        else:
            break
    left -= used
    keep_h = []
    for m in reversed(hist):
        c = est(m.content)
        if c > left:
            break
        keep_h.append(m); left -= c
    return keep_h[::-1], kept
