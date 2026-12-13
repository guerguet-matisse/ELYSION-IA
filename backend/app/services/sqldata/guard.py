"""Contrôle des requêtes SQL écrites par le modèle, AVANT toute exécution. Le modèle ne décide jamais des accès :
- une seule instruction, et c'est une lecture (SELECT / UNION…) ; aucune écriture, aucun « SELECT INTO », aucun verrou ;
- uniquement les tables autorisées pour CET utilisateur (noms courts sans schéma), et seulement leurs colonnes autorisées
  (« * » est remplacé par ces colonnes ; une colonne inconnue ou exclue fait échouer la requête) ;
- uniquement des fonctions de calcul courantes (liste fermée : pas de lecture de fichier, de pause, de base externe…) ;
- nombre de lignes plafonné ; traduction vers le dialecte réel (SQL Server, MySQL, PostgreSQL)."""
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, OptimizeError, SqlglotError
from sqlglot.optimizer.qualify import qualify

READ = "postgres"  # le modèle écrit du SQL standard (style PostgreSQL), traduit ensuite
OUT = {"mssql": "tsql", "mysql": "mysql", "postgresql": "postgres", "sqlite": "sqlite"}

FUNCS = {  # fonctions autorisées (classes sqlglot)
    "Count", "Sum", "Avg", "Min", "Max", "Round", "Abs", "Coalesce", "Nullif", "Greatest", "Least", "Floor", "Ceil",
    "Lower", "Upper", "Trim", "Length", "Substring", "Concat", "ConcatWs", "Left", "Right", "Replace", "StrPosition",
    "Cast", "TryCast", "Extract", "DateTrunc", "TimestampTrunc", "Year", "Month", "Day", "Quarter", "Week", "DayOfWeek",
    "DateDiff", "DateAdd", "DateSub", "CurrentDate", "CurrentTimestamp", "CurrentDatetime", "If", "Case", "Mod",
    "CountIf", "Stddev", "StddevPop", "StddevSamp", "Variance", "Median", "RowNumber", "Rank", "DenseRank", "Lag",
    "Lead", "Exists", "FirstValue", "LastValue", "ArrayAgg", "GroupConcat", "StringAgg", "Date", "TsOrDsToDate", "StrToDate",
    "TimeToStr", "ToChar", "Sign", "Sqrt", "Pow", "Ln", "Exp", "Log", "Interval", "Div", "SafeDivide", "ApproxDistinct",
}
FORBIDDEN = tuple(getattr(exp, n) for n in ("Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command",
                                            "Into", "Lock", "Set", "Use", "TruncateTable", "Copy", "LoadData", "Pragma",
                                            "Grant", "Revoke", "Transaction", "Commit", "Rollback", "Describe", "Show")
                  if hasattr(exp, n))


class QueryRejected(Exception):
    pass


def check(sql: str, tables: dict[str, list[str]], dialect: str, limit: int = 200,
          real_names: dict[str, tuple[str | None, str]] | None = None) -> tuple[str, set[str]]:
    """tables : {nom_court: [colonnes autorisées]}. → (SQL prêt pour la base, noms courts utilisés)."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise QueryRejected("requête vide")
    try:
        stmts = [s for s in sqlglot.parse(sql, read=READ) if s is not None]
    except (ParseError, SqlglotError) as e:
        raise QueryRejected(f"syntaxe SQL invalide ({str(e).splitlines()[0][:150]})") from e
    if len(stmts) != 1:
        raise QueryRejected("une seule instruction est autorisée")
    q = stmts[0]
    if not isinstance(q, exp.Query):
        raise QueryRejected("seules les lectures (SELECT) sont autorisées")
    for node in q.walk():
        if isinstance(node, FORBIDDEN):
            raise QueryRejected(f"instruction interdite : {type(node).__name__}")
        if isinstance(node, exp.Anonymous) or (isinstance(node, exp.Func) and not isinstance(node, exp.Connector)
                                                  and type(node).__name__ not in FUNCS):
            name = node.name if isinstance(node, exp.Anonymous) else type(node).__name__
            raise QueryRejected(f"fonction non autorisée : {name}")
    ctes = {c.alias_or_name.lower() for c in q.find_all(exp.CTE)}
    used = set()
    for t in q.find_all(exp.Table):
        if t.args.get("db") or t.args.get("catalog"):
            raise QueryRejected(f"table non autorisée : {t.sql(READ)}")
        n = t.name.lower()
        if n in ctes:
            continue
        if n not in tables:
            raise QueryRejected(f"table non autorisée : {t.name}")
        used.add(n)
    if not used:
        raise QueryRejected("aucune table autorisée dans la requête")
    schema = {n: {c: "TEXT" for c in tables[n]} for n in used}
    try:
        q = qualify(q, schema=schema, dialect=READ, validate_qualify_columns=True, quote_identifiers=True,
                    identify=True)
    except (OptimizeError, SqlglotError) as e:
        raise QueryRejected(f"colonne non autorisée ou inconnue ({str(e).splitlines()[0][:150]})") from e
    for t in q.find_all(exp.Table):  # noms courts → vraies tables (après contrôle)
        n = t.name.lower()
        if n in used and real_names and n in real_names:
            sch, real = real_names[n]
            t.set("this", exp.to_identifier(real, quoted=True))
            if sch:
                t.set("db", exp.to_identifier(sch, quoted=True))
            if not t.alias:
                t.set("alias", exp.TableAlias(this=exp.to_identifier(n, quoted=True)))
    if isinstance(q, exp.Select):
        cur = q.args.get("limit")
        n = cur.expression.to_py() if cur is not None and isinstance(cur.expression, exp.Literal) else None
        if n is None or not isinstance(n, int) or n > limit:
            q = q.limit(limit)
    else:  # UNION… : enveloppe
        q = exp.select("*").from_(q.subquery("_r")).limit(limit)
    try:
        return q.sql(dialect=OUT[dialect]), used
    except SqlglotError as e:
        raise QueryRejected(f"traduction impossible vers {dialect} ({e})") from e
