"""Banc d'évaluation : rejoue des questions de référence dans le VRAI pipeline (droits, recherche, modèle) et mesure
la qualité. Rien n'est enregistré dans l'historique : une conversation temporaire est créée puis supprimée.

Format (une question JSON par ligne, fichier .jsonl) :
  {"question": "...", "as": "email@entreprise.fr",           # utilisateur dont les droits s'appliquent
   "expect_sources": ["contrat_dupont"],                    # titre (extrait) qui doit être retrouvé et cité
   "expect_terms": ["15 000|15000"],                        # termes attendus dans la réponse (| = alternatives)
   "forbid_sources": ["budget_2026"], "forbid_terms": [...], # ne doit JAMAIS apparaître (fuite de droits)
   "expect_no_answer": false}                               # true : aucune source ne doit être citée
"""
import json
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Conversation, Tenant, User
from app.schemas.chat import MessageIn
from app.services.ai.base import AIError
from app.services.rag.answer import finalize

DEMO_CASES = Path(__file__).resolve().parent.parent / "eval" / "demo.jsonl"
KEYS = {"question", "as", "expect_sources", "expect_terms", "forbid_sources", "forbid_terms", "expect_no_answer", "id"}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower().replace(" ", " ").replace("\xa0", " "))
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def has(text: str, term: str) -> bool:
    return any(norm(alt) in norm(text) for alt in term.split("|") if alt.strip())


@dataclass
class Case:
    question: str
    as_user: str
    id: str = ""
    expect_sources: list[str] = field(default_factory=list)
    expect_terms: list[str] = field(default_factory=list)
    forbid_sources: list[str] = field(default_factory=list)
    forbid_terms: list[str] = field(default_factory=list)
    expect_no_answer: bool = False


@dataclass
class Result:
    id: str
    question: str
    user: str
    ok: bool = True
    leak: bool = False
    retrieved: list[str] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)
    answer: str | None = None
    problems: list[str] = field(default_factory=list)
    seconds: float = 0.0


class _RetrievalOnly:  # mode --no-llm : le pipeline s'exécute jusqu'au prompt, sans appeler de modèle
    name, is_external = "aucun", False

    def chat(self, messages):
        raise AIError("mode recherche seule")


def load_cases(path: str | Path) -> list[Case]:
    out = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"ligne {i} : JSON invalide ({e.msg})")
        if not isinstance(d, dict) or not d.get("question") or not d.get("as"):
            raise ValueError(f"ligne {i} : « question » et « as » sont obligatoires")
        if extra := set(d) - KEYS:
            raise ValueError(f"ligne {i} : champ(s) inconnu(s) {sorted(extra)}")
        for k in ("expect_sources", "expect_terms", "forbid_sources", "forbid_terms"):
            if not isinstance(d.get(k, []), list) or not all(isinstance(x, str) for x in d.get(k, [])):
                raise ValueError(f"ligne {i} : « {k} » doit être une liste de textes")
        out.append(Case(question=d["question"], as_user=d["as"].strip().lower(), id=str(d.get("id") or i),
                        expect_sources=d.get("expect_sources", []), expect_terms=d.get("expect_terms", []),
                        forbid_sources=d.get("forbid_sources", []), forbid_terms=d.get("forbid_terms", []),
                        expect_no_answer=bool(d.get("expect_no_answer", False))))
    if not out:
        raise ValueError("aucune question dans le fichier")
    return out


def _check(c: Case, r: Result, use_llm: bool) -> None:
    seen = r.retrieved + r.cited
    for f in c.forbid_sources:
        if any(has(t, f) for t in seen):
            r.leak = True; r.problems.append(f"FUITE : source interdite « {f} » transmise")
    for f in c.forbid_terms:
        if r.answer and has(r.answer, f):
            r.leak = True; r.problems.append(f"FUITE : terme interdit « {f} » dans la réponse")
    if c.expect_no_answer:
        if (r.cited if use_llm else r.retrieved):
            r.problems.append("une source a été utilisée alors qu'aucune ne devait l'être")
    else:
        for e in c.expect_sources:
            if not any(has(t, e) for t in r.retrieved):
                r.problems.append(f"source « {e} » non retrouvée")
            elif use_llm and not any(has(t, e) for t in r.cited):
                r.problems.append(f"source « {e} » retrouvée mais non citée")
        if use_llm:
            for e in c.expect_terms:
                if not r.answer or not has(r.answer, e):
                    r.problems.append(f"terme « {e} » absent de la réponse")
    r.ok = not r.problems


def run_case(db: Session, tenant: Tenant, c: Case, ai, emb, s, rr=None, use_llm: bool = True) -> Result:
    from app.api.v1.chat import _prepare  # import tardif : évite le cycle api ↔ services
    r = Result(id=c.id, question=c.question, user=c.as_user)
    ai = ai if ai is not None and use_llm else _RetrievalOnly()
    u = db.scalar(select(User).where(User.tenant_id == tenant.id, User.email == c.as_user, User.is_active))
    if not u:
        r.ok = False; r.problems.append(f"utilisateur « {c.as_user} » introuvable ou désactivé")
        return r
    conv = Conversation(tenant_id=tenant.id, user_id=u.id, title="Évaluation")
    db.add(conv); db.flush()
    t0 = time.perf_counter()
    try:
        t = _prepare(conv.id, MessageIn(content=c.question, use_documents=True), db, u, ai, emb, s, rr)
        r.retrieved = [t.docs[h.document_id].title for h in t.hits]
        if t.msgs is None:
            r.answer = t.immediate
        elif use_llm:
            try:
                r.answer, src = finalize(ai.chat(t.msgs), t.hits, t.docs)
                r.cited = [x["title"] for x in src if x["cited"]]
            except AIError as e:
                r.problems.append(f"moteur IA indisponible : {e}")
    except Exception as e:  # une question en erreur ne doit pas arrêter tout le banc
        r.problems.append(f"erreur : {getattr(e, 'detail', e)}")
    finally:
        r.seconds = round(time.perf_counter() - t0, 2)
        db.rollback()  # la conversation temporaire disparaît, rien n'est enregistré
    _check(c, r, use_llm and not r.problems)  # en cas d'erreur : seules les vérifications de recherche/fuite s'appliquent
    return r


def summarize(results: list[Result], use_llm: bool) -> dict:
    n = len(results) or 1
    return {"questions": len(results), "passed": sum(r.ok for r in results), "score": round(100 * sum(r.ok for r in results) / n),
            "leaks": sum(r.leak for r in results), "mode": "complet (modèle IA)" if use_llm else "recherche seule",
            "avg_seconds": round(sum(r.seconds for r in results) / n, 2)}


def run_eval(db: Session, tenant_name: str, cases: list[Case], ai, emb, s, rr=None, use_llm: bool = True) -> dict:
    t = db.scalar(select(Tenant).where(Tenant.name == tenant_name))
    if not t:
        raise ValueError(f"entreprise « {tenant_name} » introuvable")
    results = [run_case(db, t, c, ai, emb, s, rr, use_llm) for c in cases]
    return {"summary": summarize(results, use_llm), "results": [asdict(r) for r in results]}


def render(rep: dict) -> str:
    s = rep["summary"]
    lines = [f"{'✔' if r['ok'] else '✘'} [{r['id']}] {r['question'][:70]}  ({r['user']}, {r['seconds']} s)"
             + "".join(f"\n      - {p}" for p in r["problems"]) for r in rep["results"]]
    lines.append(f"\nScore : {s['passed']}/{s['questions']} ({s['score']} %) — mode {s['mode']} — {s['avg_seconds']} s/question en moyenne")
    lines.append("AUCUNE fuite de droits détectée." if not s["leaks"] else f"⚠ {s['leaks']} FUITE(S) DE DROITS : à corriger avant toute mise en production.")
    return "\n".join(lines)
