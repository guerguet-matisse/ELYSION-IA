import re
import unicodedata

_RAW = """le la les un une des du de d l au aux et ou en dans sur sous par pour avec sans ce cet cette ces mon ma mes ton ta
tes son sa ses notre nos votre vos leur leurs qui que quoi dont où est sont été être avoir ont fait faire pas plus ne se
il elle ils elles je tu nous vous on y a ai as retrouve trouve trouver donne moi dis dans quel quelle quels quelles
comment combien quand est-ce"""


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


STOP = set(_RAW.split()) | {strip_accents(w) for w in _RAW.split()}


def tokenize(s: str, accents: bool = False) -> list[str]:
    s = s.lower()
    if not accents:
        s = strip_accents(s)
    return [t for t in re.findall(r"\w+", s) if len(t) >= 3 and t not in STOP]


SMALL_TALK = {strip_accents(w) for w in """bonjour bonsoir salut coucou hello hey merci beaucoup presente presenter presentes
presentation toi vous peux pouvez faire fais aide aider aides capable capables vas allez bien super cool parfait daccord
revoir bientot bye ciao elysion assistant""".split()}


def is_small_talk(text: str) -> bool:
    """Salutation / question sur l'assistant : pas de recherche documentaire."""
    toks = tokenize(text)
    return len(text) <= 120 and all(t in SMALL_TALK for t in toks)
