"""Chemin PostgreSQL réel (pgvector, plein texte français, migrations, sauvegarde). Lancé avec ELYSION_TEST_DATABASE_URL, sinon ignoré."""
import importlib.util
import os
from pathlib import Path
import pytest
from fakes import FakeEmbedder
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.models import DataSource, Document, DocumentChunk, Tenant
from app.services.search.retrieval import PgRetriever, PyRetriever

PG_URL = os.environ.get("ELYSION_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="PostgreSQL requis (ELYSION_TEST_DATABASE_URL)")
GOOD = "aB3dE5gH7jK9mN1pQ3sU5wY7zC9eG1iK3mO5"
TEXTS = ["Procédure de maintenance des machines : graisser les axes chaque mois.",
         "Les contrats signés en 2025 avec le fournisseur Dupont.",
         "Facture de septembre : montant 450 euros.",
         "Recette de la tarte aux pommes et de la pâte brisée."]


def fresh_db(name):
    admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")); c.execute(text(f"CREATE DATABASE {name}"))
    admin.dispose()
    return make_url(PG_URL).set(database=name).render_as_string(hide_password=False)


def drop_db(name):
    admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    admin.dispose()


def migrate(url, monkeypatch, rev="head"):
    from alembic import command
    from alembic.config import Config
    from app.core import config
    monkeypatch.setenv("ELYSION_DATABASE_URL", url); monkeypatch.setenv("ELYSION_SECRET_KEY", GOOD)
    config.get_settings.cache_clear()
    cfg = Config("alembic.ini"); cfg.set_main_option("script_location", "alembic")
    command.upgrade(cfg, rev)
    config.get_settings.cache_clear()
    return cfg


@pytest.fixture
def corpus(db):
    t = Tenant(name="T"); db.add(t); db.flush()
    src = DataSource(tenant_id=t.id, name="s", kind="filesystem", config={}); db.add(src); db.flush()
    emb, ids = FakeEmbedder(), []
    for i, txt in enumerate(TEXTS):
        d = Document(tenant_id=t.id, data_source_id=src.id, source_uid=f"d{i}", path=f"d{i}.txt", title=f"d{i}", acl=["tenant:*"], index_state="indexed")
        db.add(d); db.flush(); ids.append(d.id)
        db.add(DocumentChunk(tenant_id=t.id, document_id=d.id, position=0, content=txt, embedding=emb.embed([txt])[0]))
    db.commit()
    return t.id, ids, emb


def test_extensions_and_unaccent(db):
    assert db.get_bind().dialect.name == "postgresql"
    assert db.execute(text("select count(*) from pg_extension where extname = 'vector'")).scalar() == 1
    assert db.execute(text("select elysion_unaccent('Œuvre à façon, Éléphant ñ')")).scalar() == "Oeuvre a facon, Elephant n"


def test_pgvector_matches_python_reference(db, corpus):
    tid, ids, emb = corpus
    q = emb.embed(["maintenance des machines"])[0]
    pg, py = PgRetriever().vector(db, tid, ids, q), PyRetriever().vector(db, tid, ids, q)
    assert [h.chunk_id for h in pg] == [h.chunk_id for h in py] and pg[0].content.startswith("Procédure")
    assert all(abs(a.cos - b.cos) < 1e-5 for a, b in zip(pg, py))
    assert len(PgRetriever().vector(db, tid, ids[:1], q)) == 1  # restreint aux documents autorisés


def test_fulltext_french_accents_and_stemming(db, corpus):
    tid, ids, _ = corpus
    lex = lambda q: [h.content[:12] for h in PgRetriever().lexical(db, tid, ids, q)]
    assert lex("procedure maintenance")[0].startswith("Procédure")  # sans accent
    assert lex("procédure")[0].startswith("Procédure")
    assert any(c.startswith("Les contrats") for c in lex("contrat"))  # racinisation
    assert lex("pate brisee")[0].startswith("Recette")
    assert lex("xyzinconnu") == [] and lex("de la") == []
    assert PgRetriever().lexical(db, tid, ids[:1], "contrat") == []


def test_migrations_on_fresh_postgres(monkeypatch):
    from alembic import command
    from app.core.config import Settings
    from app.deploy_check import run_checks
    url = fresh_db("elysion_mig_test")
    cfg = migrate(url, monkeypatch)
    rep = {n: (l, m) for n, l, m in run_checks(Settings(secret_key=GOOD, database_url=url, ollama_url="http://127.0.0.1:9"))}
    assert rep["base"][0] == "OK" and rep["pgvector"][0] == "OK" and rep["recherche FR"][0] == "OK" and rep["migrations"] == ("OK", "version 0005")
    eng = create_engine(url)
    with eng.connect() as c:
        q = lambda s: c.execute(text(s)).scalar()
        assert q("select count(*) from information_schema.tables where table_schema='public' and table_name <> 'alembic_version'") == 18  # + message_feedback (0004), devices (0005)
        assert q("select count(*) from pg_indexes where indexname in ('ix_chunks_emb','ix_chunks_fts_unaccent')") == 2
        assert q("select count(*) from pg_indexes where indexname = 'ix_chunks_fts'") == 0
        c.execute(text("SET enable_seqscan = off"))
        plan = " ".join(r[0] for r in c.execute(text("EXPLAIN SELECT id FROM document_chunks ORDER BY embedding <=> (SELECT array_fill(0.1::real, ARRAY[1024])::vector) LIMIT 5")))
        assert "ix_chunks_emb" in plan
        plan = " ".join(r[0] for r in c.execute(text("EXPLAIN SELECT id FROM document_chunks WHERE to_tsvector('french', elysion_unaccent(content)) @@ to_tsquery('french','contrat')")))
        assert "ix_chunks_fts_unaccent" in plan
    with eng.begin() as c:  # reprise depuis un schéma d'avant le Sprint 6
        c.execute(text("ALTER TABLE users DROP COLUMN failed_logins")); c.execute(text("ALTER TABLE users DROP COLUMN locked_until"))
        c.execute(text("DROP TABLE sessions")); c.execute(text("UPDATE alembic_version SET version_num='0001'"))
    migrate(url, monkeypatch)
    with eng.connect() as c:
        assert c.execute(text("select count(*) from information_schema.columns where table_name='users' and column_name in ('failed_logins','locked_until')")).scalar() == 2
        assert c.execute(text("select to_regclass('public.sessions')")).scalar() == "sessions"
    eng.dispose()
    command.downgrade(cfg, "0002"); command.upgrade(cfg, "head")
    drop_db("elysion_mig_test")


def test_backup_and_restore_roundtrip_with_real_pg_tools(tmp_path, monkeypatch):
    """Les vrais pg_dump / pg_restore, avec les options exactes de infrastructure/scripts/{backup,restore}.py."""
    import pgserver
    root = Path(__file__).resolve().parents[2] / "infrastructure" / "scripts"
    def load(n):
        sp = importlib.util.spec_from_file_location(n, root / f"{n}.py"); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
    backup, restore = load("backup"), load("restore")
    monkeypatch.setenv("PATH", str(Path(pgserver.__file__).parent / "pginstall" / "bin") + os.pathsep + os.environ["PATH"])
    sock = make_url(PG_URL).query["host"]
    src_url, _ = fresh_db("elysion_bk_src"), fresh_db("elysion_bk_dst")
    migrate(src_url, monkeypatch)
    src = create_engine(src_url)
    with src.begin() as c:
        c.execute(text("INSERT INTO tenants (id, name, is_active, created_at) VALUES ('t1', 'Acme', true, now())"))
        c.execute(text("INSERT INTO data_sources (id, tenant_id, name, kind, config, secret_ref, is_active, created_at) VALUES ('s1','t1','Mails','m365','{}','chiffre-opaque', true, now())"))
    src.dispose()
    args = lambda d: ["-h", sock, "-U", "postgres", "-d", d]
    dump = backup.run_backup(tmp_path / "bk", keep=2, exec_prefix=[], pg_args=args("elysion_bk_src"))
    assert dump.stat().st_size > 1000 and dump.read_bytes()[:5] == b"PGDMP"
    for _ in range(2):  # 2e passage : par-dessus des données existantes (--clean)
        restore.run_restore(dump, exec_prefix=[], pg_args=args("elysion_bk_dst"), stop=[], start=[])
    dst = create_engine(make_url(PG_URL).set(database="elysion_bk_dst").render_as_string(hide_password=False))
    with dst.connect() as c:
        q = lambda s: c.execute(text(s)).scalar()
        assert q("select name from tenants") == "Acme" and q("select secret_ref from data_sources") == "chiffre-opaque"
        assert q("select version_num from alembic_version") == "0005" and q("select elysion_unaccent('Procédure')") == "Procedure"
        assert q("select count(*) from pg_indexes where indexname in ('ix_chunks_emb','ix_chunks_fts_unaccent')") == 2
    dst.dispose(); drop_db("elysion_bk_src"); drop_db("elysion_bk_dst")


def test_sql_connector_on_real_postgres():
    """Base « client » PostgreSQL réelle : description, requête contrôlée, transaction en lecture seule."""
    from sqlalchemy import create_engine, text
    from app.connectors.sql import describe, read_only
    from app.services.sqldata.guard import check
    url = fresh_db("elysion_erp_client")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS erp CASCADE; CREATE SCHEMA erp; "
                       "CREATE TABLE erp.factures (id int primary key, montant numeric, statut text, iban text); "
                       "INSERT INTO erp.factures VALUES (1, 100, 'impayée', 'X'), (2, 50, 'payée', 'Y'), (3, 25, 'impayée', 'Z')"))
    t = {x["name"]: x for x in describe(eng)}
    assert t["erp.factures"]["key"] == "id"
    sql, _ = check("select statut, sum(montant) total from factures group by statut order by total desc",
                   {"factures": ["id", "montant", "statut"]}, "postgresql", 200, {"factures": ("erp", "factures")})
    with eng.connect() as c:
        read_only(c)
        assert [tuple(r) for r in c.execute(text(sql))] == [("impayée", 125), ("payée", 50)]
        c.rollback()
    with eng.connect() as c:
        read_only(c)
        with pytest.raises(Exception, match="read-only"):
            c.execute(text("DELETE FROM erp.factures"))
    eng.dispose()
    drop_db("elysion_erp_client")
