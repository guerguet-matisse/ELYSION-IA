"""Comparaison de deux documents indexés (texte reconstitué depuis les morceaux)."""
import difflib
import re

MAX_LINES = 20000


def lines(text: str) -> list[str]:
    out = []
    for l in text.replace("\r", "").split("\n"):
        l = re.sub(r"\s+", " ", l).strip()
        if l:
            out.append(l)
    return out[:MAX_LINES]


def diff(a: str, b: str, context: int = 2) -> dict:
    la, lb = lines(a), lines(b)
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    blocks, added, removed = [], 0, 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            seg = la[i1:i2]
            if len(seg) > 2 * context + 1:  # on replie les longues parties identiques
                blocks += [{"op": "equal", "text": t} for t in seg[:context]]
                blocks.append({"op": "skip", "text": f"{len(seg) - 2 * context} ligne(s) identique(s)"})
                blocks += [{"op": "equal", "text": t} for t in seg[-context:]]
            else:
                blocks += [{"op": "equal", "text": t} for t in seg]
            continue
        if tag in ("delete", "replace"):
            blocks += [{"op": "del", "text": t} for t in la[i1:i2]]; removed += i2 - i1
        if tag in ("insert", "replace"):
            blocks += [{"op": "add", "text": t} for t in lb[j1:j2]]; added += j2 - j1
    if blocks and blocks[0]["op"] == "equal" and not (added or removed):
        blocks = [{"op": "skip", "text": f"{len(la)} ligne(s) identique(s)"}]
    return {"similarity": round(sm.ratio(), 4), "added": added, "removed": removed, "blocks": blocks}


def changes_text(d: dict, max_chars: int) -> str:
    """Résumé textuel des seules modifications, pour le modèle (borné en taille)."""
    out, n = [], 0
    for b in d["blocks"]:
        if b["op"] in ("add", "del"):
            l = ("+ " if b["op"] == "add" else "- ") + b["text"]
            if n + len(l) > max_chars:
                out.append("[… modifications tronquées …]"); break
            out.append(l); n += len(l) + 1
    return "\n".join(out)
