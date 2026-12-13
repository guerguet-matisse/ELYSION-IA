import re
import unicodedata
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.api.v1.sources import _need_vault, _src, admin
from app.connectors.sql import Conn, SqlSourceError, describe, engine_factory
from app.database.session import get_db
from app.models import DataSource, User
from app.schemas.sources import SourceOut
from app.schemas.sqlsource import SqlConnIn, SqlSourceIn, SqlTableIn
from app.security import audit
from app.security.vault import Vault, VaultError, get_vault

router = APIRouter(tags=["sources"])


def _describe(factory, conn: Conn, password: str) -> list[dict]:
    eng = factory(conn, password)
    try:
        return describe(eng)
    finally:
        eng.dispose()


def _alias(label: str, taken: set[str]) -> str:
    a = unicodedata.normalize("NFKD", label.lower()).encode("ascii", "ignore").decode()
    a = re.sub(r"[^a-z0-9]+", "_", a).strip("_") or "table"
    if a[0].isdigit():
        a = "t_" + a
    base, i = a[:40], 2
    a = base
    while a in taken:
        a, i = f"{base}_{i}", i + 1
    taken.add(a)
    return a


def _tables(found: list[dict], wanted: list[SqlTableIn]) -> list[dict]:
    """Vérifie chaque table et colonne contre la base RÉELLE ; fige les types pour la génération de requêtes."""
    by = {t["name"].lower(): t for t in found}
    out, taken = [], set()
    for w in wanted:
        t = by.get(w.name.lower())
        if not t:
            raise HTTPException(400, f"Table introuvable ou inaccessible : {w.name}")
        types = {c["name"]: c["type"] for c in t["columns"]}
        real = {c.lower(): c for c in types}
        cols = []
        for c in w.columns:
            if c.lower() not in real:
                raise HTTPException(400, f"Colonne introuvable : {w.name}.{c}")
            cols.append(real[c.lower()])
        key = real.get((w.key or "").lower()) if w.key else None
        title = real.get((w.title_column or "").lower()) if w.title_column else None
        if w.index and not key:
            raise HTTPException(400, f"{w.label} : choisissez la colonne identifiant (requise pour les fiches)")
        if key and key not in cols:
            cols.insert(0, key)
        if title and title not in cols:
            raise HTTPException(400, f"{w.label} : la colonne de titre doit faire partie des colonnes autorisées")
        if not (w.index or w.analytics):
            raise HTTPException(400, f"{w.label} : activez au moins les fiches ou les questions chiffrées")
        out.append({"name": t["name"], "label": w.label.strip(), "alias": _alias(w.label, taken), "description": w.description.strip(),
                    "columns": cols, "types": {c: types[c] for c in cols}, "key": key, "title_column": title,
                    "acl": w.acl, "index": w.index, "analytics": w.analytics})
    return out


def _conn_cfg(b: SqlConnIn) -> dict:
    return {"dialect": b.dialect, "host": b.host, "port": b.port, "database": b.database, "username": b.username, "ssl": b.ssl}


@router.post("/data-sources/sql/test")
def test_connection(b: SqlConnIn, db: Session = Depends(get_db), u: User = Depends(admin), factory=Depends(engine_factory)):
    """Teste la connexion et liste les tables (le mot de passe n'est pas conservé)."""
    try:
        tables = _describe(factory, Conn.from_config(_conn_cfg(b)), b.password)
    except SqlSourceError as e:
        audit.log(db, u.tenant_id, u.id, "source.sql_test", b.host, detail={"ok": False}); db.commit()
        raise HTTPException(400, str(e))
    audit.log(db, u.tenant_id, u.id, "source.sql_test", b.host, detail={"ok": True, "tables": len(tables)}); db.commit()
    return {"tables": tables}


@router.post("/data-sources/sql", response_model=SourceOut, status_code=201)
def create_sql(b: SqlSourceIn, db: Session = Depends(get_db), u: User = Depends(admin),
               vault: Vault | None = Depends(get_vault), factory=Depends(engine_factory)):
    v = _need_vault(vault)
    cfg = _conn_cfg(b)
    try:
        found = _describe(factory, Conn.from_config(cfg), b.password)
    except SqlSourceError as e:
        raise HTTPException(400, str(e))
    src = DataSource(tenant_id=u.tenant_id, name=b.name, kind="sql", secret_ref=v.encrypt(b.password),
                     config={**cfg, "tables": _tables(found, b.tables), "max_rows": b.max_rows, "allow_external": b.allow_external})
    db.add(src)
    audit.log(db, u.tenant_id, u.id, "source.create", b.name, detail={"kind": "sql", "dialect": b.dialect, "tables": len(b.tables)})
    db.commit()
    return src


def _stored(db, u, sid, vault, factory):
    src = _src(db, u, sid)
    if src.kind != "sql":
        raise HTTPException(400, "Cette source n'est pas une base SQL")
    try:
        pwd = _need_vault(vault).decrypt(src.secret_ref or "")
        return src, _describe(factory, Conn.from_config(src.config), pwd)
    except (VaultError, SqlSourceError) as e:
        raise HTTPException(400, str(e))


@router.get("/data-sources/{sid}/sql/tables")
def list_tables(sid: str, db: Session = Depends(get_db), u: User = Depends(admin),
                vault: Vault | None = Depends(get_vault), factory=Depends(engine_factory)):
    src, found = _stored(db, u, sid, vault, factory)
    return {"tables": found, "configured": src.config.get("tables", [])}


@router.put("/data-sources/{sid}/sql/tables", response_model=SourceOut)
def set_tables(sid: str, tables: list[SqlTableIn], db: Session = Depends(get_db), u: User = Depends(admin),
               vault: Vault | None = Depends(get_vault), factory=Depends(engine_factory)):
    if not 1 <= len(tables) <= 100:
        raise HTTPException(422, "Entre 1 et 100 tables")
    src, found = _stored(db, u, sid, vault, factory)
    src.config = {**src.config, "tables": _tables(found, tables)}  # nouvel objet : SQLAlchemy détecte le changement
    audit.log(db, u.tenant_id, u.id, "source.sql_tables", src.name, detail={"tables": len(tables)})
    db.commit()
    return src
