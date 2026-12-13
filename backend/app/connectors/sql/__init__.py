"""Connecteur bases SQL (SQL Server, MySQL / MariaDB, PostgreSQL) — lecture seule."""
import re
from dataclasses import dataclass
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError

# dialecte ELYSION → (pilote SQLAlchemy, port par défaut, dialecte sqlglot)
DIALECTS = {"mssql": ("mssql+pymssql", 1433, "tsql"), "mysql": ("mysql+pymysql", 3306, "mysql"),
            "postgresql": ("postgresql+psycopg", 5432, "postgres")}
SYSTEM_SCHEMAS = {"information_schema", "pg_catalog", "pg_toast", "sys", "guest", "mysql", "performance_schema", "sysdiagnostics"}
TIMEOUT_S = 15
NAME = re.compile(r"^[^\x00-\x1f;]{1,256}$")


class SqlSourceError(Exception):
    pass


@dataclass
class Conn:
    dialect: str
    host: str
    port: int | None
    database: str
    username: str
    ssl: bool = False

    @classmethod
    def from_config(cls, c: dict) -> "Conn":
        return cls(c["dialect"], c["host"], c.get("port"), c["database"], c["username"], bool(c.get("ssl")))


def make_engine(c: Conn, password: str) -> Engine:
    if c.dialect not in DIALECTS:
        raise SqlSourceError(f"Moteur non pris en charge : {c.dialect}")
    driver, port, _ = DIALECTS[c.dialect]
    args: dict = {}
    if c.dialect == "postgresql":
        args = {"connect_timeout": TIMEOUT_S, "sslmode": "require" if c.ssl else "prefer",
                "options": f"-c statement_timeout={TIMEOUT_S * 1000} -c default_transaction_read_only=on"}
    elif c.dialect == "mysql":
        args = {"connect_timeout": TIMEOUT_S, "read_timeout": TIMEOUT_S * 4, "charset": "utf8mb4"}
        if c.ssl:
            args["ssl"] = {"check_hostname": False}
    else:
        args = {"login_timeout": TIMEOUT_S, "timeout": TIMEOUT_S * 4, "charset": "UTF-8"}
    url = URL.create(driver, username=c.username, password=password, host=c.host, port=c.port or port, database=c.database)
    return create_engine(url, connect_args=args, poolclass=None, pool_pre_ping=True, pool_size=2, max_overflow=0)


def engine_factory():
    """Dépendance FastAPI (remplacée en test)."""
    return make_engine


def read_only(conn) -> None:
    """Protection en plus du compte en lecture seule (recommandé) : transaction en lecture seule et délai maximal.
    Selon le moteur RÉEL de la connexion."""
    dialect = conn.dialect.name
    if dialect == "postgresql":
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text(f"SET LOCAL statement_timeout = {TIMEOUT_S * 1000}"))
    elif dialect == "mysql":
        conn.execute(text(f"SET SESSION max_execution_time = {TIMEOUT_S * 1000}"))
        conn.execute(text("SET SESSION TRANSACTION READ ONLY"))
    elif dialect == "mssql":
        conn.execute(text("SET LOCK_TIMEOUT 5000"))
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
    elif dialect == "sqlite":  # tests
        conn.exec_driver_sql("PRAGMA query_only = ON")


def describe(engine: Engine, limit: int = 300) -> list[dict]:
    """Tables et vues accessibles : [{name, columns: [{name, type}], key}]."""
    try:
        insp = inspect(engine)
        default = insp.default_schema_name
        schemas = [s for s in insp.get_schema_names() if s.lower() not in SYSTEM_SCHEMAS and not s.lower().startswith(("db_", "pg_"))]
        out = []
        for sch in schemas:
            names = insp.get_table_names(schema=sch) + insp.get_view_names(schema=sch)
            for t in sorted(names):
                cols = [{"name": c["name"], "type": str(c["type"]).split("(")[0].upper()} for c in insp.get_columns(t, schema=sch)]
                try:
                    key = (insp.get_pk_constraint(t, schema=sch) or {}).get("constrained_columns") or []
                except (SQLAlchemyError, NotImplementedError):
                    key = []
                out.append({"name": t if sch == default else f"{sch}.{t}", "columns": cols, "key": key[0] if len(key) == 1 else None})
                if len(out) >= limit:
                    return out
        return out
    except SQLAlchemyError as e:
        raise SqlSourceError(clean_error(e)) from e


def clean_error(e: Exception) -> str:
    """Message d'erreur sans mot de passe ni URL de connexion."""
    msg = str(getattr(e, "orig", None) or e).split("\n")[0]
    msg = re.sub(r"://[^@\s]*@", "://***@", msg)
    return f"Base injoignable ou refusée : {msg[:300]}"


def split_name(name: str) -> tuple[str | None, str]:
    if not NAME.match(name):
        raise SqlSourceError(f"Nom de table invalide : {name!r}")
    sch, _, t = name.rpartition(".")
    return (sch or None), t
