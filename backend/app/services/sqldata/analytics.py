"""Questions chiffrées sur les bases SQL : le modèle propose une requête, le serveur la contrôle (guard.py) avec les
tables autorisées pour l'utilisateur, l'exécute en lecture seule, puis le modèle rédige la réponse à partir du résultat."""
import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import date
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.connectors.sql import Conn, SqlSourceError, clean_error, read_only, split_name
from app.models import DataSource, User
from app.security.acl import acl_allows, user_permissions
from app.services.ai.base import AIError, ChatMessage
from app.services.sqldata.guard import QueryRejected, check
from app.services.sqldata.indexer import fmt

NUMERIC = re.compile(r"\b(combien|nombre|total|totaux|somme|moyen|moyenne|montant total|chiffre d.affaires|ca |top ?\d+|classement|"
                     r"le plus|les plus|le moins|par (mois|an|année|client|produit|ville|commercial|semaine|jour)|évolution|"
                     r"répartition|pourcentage|maximum|minimum|médiane|compte|lister|liste des|quels? (sont )?les)\b", re.I)
PROMPT_ROWS = 40
MAX_ROWS = 200

GEN = """Tu écris UNE requête SQL SELECT (SQL standard, style PostgreSQL) qui répond à la question, avec UNIQUEMENT les tables et colonnes ci-dessous.
Règles : lecture seule ; noms de tables et colonnes exactement comme indiqué ; pas de commentaire ; dates au format 'AAAA-MM-JJ' ; aujourd'hui : {today}.
Si la question ne peut pas être traitée avec ces tables, réponds exactement : NONE
Réponds uniquement avec la requête SQL.

Tables :
{schema}"""


@dataclass
class SqlDoc:  # « document » virtuel : le résultat d'une requête, cité comme une source
    id: str
    title: str
    path: str
    data_source_id: str
    extra: dict = field(default_factory=dict)


@dataclass
class Allowed:
    source: DataSource
    tables: dict  # alias → conf de table


def wants_numbers(q: str) -> bool:
    return bool(NUMERIC.search(q))


def allowed_tables(db: Session, u: User) -> list[Allowed]:
    """Tables interrogeables par CET utilisateur : permission docs:read ET ACL de la table (contrôle serveur)."""
    perms = user_permissions(db, u)
    if "admin:*" not in perms and "docs:read" not in perms:
        return []
    out = []
    for s in db.scalars(select(DataSource).where(DataSource.tenant_id == u.tenant_id, DataSource.kind == "sql", DataSource.is_active)):
        ts = {t["alias"]: t for t in s.config.get("tables", []) if t.get("analytics") and acl_allows(u, t.get("acl"))}
        if ts:
            out.append(Allowed(s, ts))
    return out


def schema_text(allowed: list[Allowed]) -> str:
    lines = []
    for a in allowed:
        for alias, t in a.tables.items():
            cols = ", ".join(f"{c} {t.get('types', {}).get(c, '')}".strip() for c in t["columns"])
            lines.append(f"- {alias} ({cols})" + (f" — {t['description']}" if t.get("description") else f" — {t['label']}"))
    return "\n".join(lines)


def extract_sql(raw: str) -> str | None:
    s = raw.strip()
    m = re.search(r"```(?:sql)?\s*(.+?)```", s, re.S | re.I)
    if m:
        s = m.group(1).strip()
    if s.upper().startswith("NONE") or not s:
        return None
    m = re.search(r"\b(with|select)\b", s, re.I)
    return s[m.start():].strip() if m else s


def result_text(cols: list[str], rows: list[tuple], total: int, capped: bool) -> str:
    head = " | ".join(cols)
    body = "\n".join(" | ".join(fmt(v) for v in r) for r in rows[:PROMPT_ROWS])
    note = ""
    if total > PROMPT_ROWS:
        note = f"\n… {total} lignes au total, {PROMPT_ROWS} affichées."
    if capped:
        note += f"\n(Résultat limité à {MAX_ROWS} lignes.)"
    return f"{head}\n{body}{note}" if rows else f"{head}\n(aucune ligne)"


class SqlAnswerError(Exception):
    pass


def run_question(db: Session, u: User, question: str, ai, engine_factory, vault, allowed: list[Allowed] | None = None):
    """→ (SqlDoc, texte du résultat pour le modèle). Lève SqlAnswerError avec un message affichable."""
    allowed = allowed if allowed is not None else allowed_tables(db, u)
    if not allowed:
        raise SqlAnswerError("aucune table de données ne vous est accessible")
    msg = [ChatMessage("system", GEN.format(today=date.today().isoformat(), schema=schema_text(allowed))),
           ChatMessage("user", question)]
    try:
        sql = extract_sql(ai.chat(msg))
    except AIError as e:
        raise SqlAnswerError(f"moteur IA indisponible ({e})") from e
    if not sql:
        raise SqlAnswerError("la question ne correspond à aucune table de données accessible")
    last: Exception | None = None
    for a in allowed:  # une requête ne porte que sur UNE base (pas de jointure entre bases)
        names = {al: t["columns"] for al, t in a.tables.items()}
        try:
            real = {al: split_name(t["name"]) for al, t in a.tables.items()}
            final, used = check(sql, names, a.source.config["dialect"], MAX_ROWS, real)
        except QueryRejected as e:
            last = e
            continue
        if vault is None:
            raise SqlAnswerError("coffre de secrets non configuré")
        t0 = time.perf_counter()
        try:
            eng = engine_factory(Conn.from_config(a.source.config), vault.decrypt(a.source.secret_ref or ""))
            try:
                with eng.connect() as conn:
                    read_only(conn)
                    res = conn.execute(text(final))
                    cols = list(res.keys())
                    rows = [tuple(r) for r in res.fetchmany(MAX_ROWS + 1)]
                    conn.rollback()
            finally:
                eng.dispose()
        except Exception as e:  # noqa: BLE001 — erreur de base : message nettoyé, jamais d'identifiants
            raise SqlAnswerError(clean_error(e).replace("Base injoignable ou refusée", "Requête refusée par la base")) from e
        capped = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        labels = ", ".join(a.tables[x]["label"] for x in sorted(used))
        doc = SqlDoc(id=f"sql:{a.source.id}:{hashlib.sha256(final.encode()).hexdigest()[:12]}", title=f"Données · {labels}",
                     path=f"sql://{a.source.name}", data_source_id=a.source.id,
                     extra={"kind": "sql", "sql": final, "columns": cols, "rows": [[fmt(v)[:200] for v in r] for r in rows[:50]],
                            "row_count": len(rows), "ms": round((time.perf_counter() - t0) * 1000)})
        return doc, result_text(cols, rows, len(rows), capped), used
    raise SqlAnswerError(f"requête refusée par le contrôle de sécurité : {last}")
