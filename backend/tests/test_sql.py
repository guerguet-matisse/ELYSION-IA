import sqlite3
import pytest
from sqlalchemy import create_engine
from fakes import FakeEmbedder
from app.connectors.sql import Conn, clean_error, engine_factory
from app.core.config import Settings, get_settings
from app.demo import DOMAIN
from app.models import AuditLog, DataSource, Document
from app.security.vault import Vault, get_vault
from app.services.ai.registry import get_provider
from app.services.sqldata.analytics import extract_sql, wants_numbers
from app.services.sqldata.guard import QueryRejected, check
from test_demo import T, demo  # noqa: F401

KEY = "x" * 43 + "="
PWD = "Lecture-Seule-2026"


class ScriptLLM:
    """Simule le modèle : 1er appel = requête SQL, 2e appel = réponse rédigée."""
    is_external, name = False, "script"

    def __init__(self, sql="SELECT COUNT(*) AS n FROM factures WHERE statut = 'impayée'", answer="Il y a 2 factures impayées [1]."):
        self.sql, self.answer, self.seen = sql, answer, []

    def chat(self, messages):
        self.seen.append(messages)
        return self.sql if "requête SQL SELECT" in messages[0].content else self.answer


@pytest.fixture
def base(tmp_path):
    p = tmp_path / "erp.db"
    c = sqlite3.connect(p)
    c.executescript("""
      CREATE TABLE clients (id INTEGER PRIMARY KEY, nom TEXT, ville TEXT, iban TEXT, commercial TEXT);
      CREATE TABLE factures (id INTEGER PRIMARY KEY, client_id INTEGER, montant REAL, date TEXT, statut TEXT);
      CREATE TABLE salaires (id INTEGER PRIMARY KEY, nom TEXT, salaire REAL);
      INSERT INTO clients VALUES (1,'Dupont SA','Reims','FR76-SECRET-1','Léa'),(2,'Martin SARL','Châlons','FR76-SECRET-2','Hugo');
      INSERT INTO factures VALUES (10,1,1200.5,'2026-03-02','payée'),(11,1,800,'2026-03-20','impayée'),(12,2,4300,'2026-04-01','impayée');
      INSERT INTO salaires VALUES (1,'Direction',8000);""")
    c.commit(); c.close()
    return p


@pytest.fixture
def sql(demo, base, db):
    c, r, h, _ = demo
    seen = []

    def factory(conn: Conn, password: str):
        seen.append(password)
        if password != PWD:  # comme une vraie base : l'erreur survient à la connexion
            return create_engine("sqlite:///file:/nonexistent/refus.db?mode=ro&uri=true")
        return create_engine(f"sqlite:///{base}")
    ov = c.app.dependency_overrides
    ov[engine_factory] = lambda: factory
    ov[get_vault] = lambda: Vault([KEY])
    llm = ScriptLLM()
    ov[get_provider] = lambda: llm
    return c, h, llm, seen


CONN = {"dialect": "postgresql", "host": "erp.local", "port": 5432, "database": "erp", "username": "elysion_ro", "password": PWD}
TABLES = [
    {"name": "clients", "label": "Clients", "columns": ["id", "nom", "ville", "commercial"], "key": "id", "title_column": "nom",
     "acl": ["tenant:*"], "description": "Fiches clients"},
    {"name": "factures", "label": "Factures", "columns": ["id", "client_id", "montant", "date", "statut"], "key": "id",
     "acl": ["role:compta", "role:admin"], "index": False},
]


def create(c, h, tables=TABLES, **kw):
    return c.post("/api/v1/data-sources/sql", headers=h["direction"], json={**CONN, "name": "ERP", "tables": tables, **kw})


def test_test_connection_lists_tables_admin_only(sql):
    c, h, _, seen = sql
    assert c.post("/api/v1/data-sources/sql/test", headers=h["employe"], json=CONN).status_code == 403
    r = c.post("/api/v1/data-sources/sql/test", headers=h["direction"], json=CONN)
    assert r.status_code == 200
    t = {x["name"]: x for x in r.json()["tables"]}
    assert set(t) >= {"clients", "factures", "salaires"} and t["clients"]["key"] == "id"
    assert "iban" in [col["name"] for col in t["clients"]["columns"]]
    assert c.post("/api/v1/data-sources/sql/test", headers=h["direction"], json={**CONN, "dialect": "oracle"}).status_code == 422


def test_create_validates_against_real_schema_and_encrypts_password(sql, db):
    c, h, _, _ = sql
    assert create(c, h, [{**TABLES[0], "name": "inexistante"}]).status_code == 400
    assert "Colonne introuvable" in create(c, h, [{**TABLES[0], "columns": ["id", "pirate"]}]).json()["detail"]
    assert create(c, h, [{**TABLES[0], "key": None}]).status_code == 400  # fiches : identifiant requis
    assert create(c, h, [{**TABLES[0], "acl": ["admin"]}]).status_code == 422
    r = create(c, h)
    assert r.status_code == 201, r.text
    src = db.get(DataSource, r.json()["id"])
    assert PWD not in str(src.config) and PWD not in (src.secret_ref or "") and Vault([KEY]).decrypt(src.secret_ref) == PWD
    t = {x["alias"]: x for x in src.config["tables"]}
    assert set(t) == {"clients", "factures"} and t["clients"]["types"]["id"] == "INTEGER" and "iban" not in t["clients"]["columns"]


def test_index_rows_with_table_acl(sql, db):
    c, h, _, _ = sql
    sid = create(c, h).json()["id"]
    job = c.post(f"/api/v1/data-sources/{sid}/index", headers=h["direction"]).json()
    assert job["status"] == "done" and job["stats"]["indexed"] == 2, job  # factures : questions chiffrées seulement
    docs = db.query(Document).filter_by(data_source_id=sid).all()
    assert sorted(d.title for d in docs) == ["Clients · Dupont SA", "Clients · Martin SARL"]
    from app.models import DocumentChunk
    body = " ".join(x.content for x in db.query(DocumentChunk).filter(DocumentChunk.document_id.in_([d.id for d in docs])))
    assert "Dupont SA" in body and "Reims" in body and "FR76" not in body  # colonne exclue jamais lue
    assert all(d.acl == ["tenant:*"] and d.meta["kind"] == "sql_row" for d in docs)
    assert c.post(f"/api/v1/data-sources/{sid}/index", headers=h["direction"]).json()["stats"]["unchanged"] == 2
    con = sqlite3.connect(str(c.app.dependency_overrides[engine_factory]()(Conn.from_config(CONN), PWD).url.database))
    con.execute("DELETE FROM clients WHERE id=2"); con.commit(); con.close()
    assert c.post(f"/api/v1/data-sources/{sid}/index", headers=h["direction"]).json()["stats"]["deleted"] == 1
    hits = c.get("/api/v1/search", headers=h["employe"], params={"q": "Dupont Reims"}).json()
    assert any("Dupont" in x["title"] for x in hits["hits"])  # fiche ouverte à tous (tenant:*)


def test_numbers_question_with_rights(sql, db):
    c, h, llm, _ = sql
    create(c, h)
    cid = c.post("/api/v1/conversations", headers=h["compta"]).json()["id"]
    m = c.post(f"/api/v1/conversations/{cid}/messages", headers=h["compta"], json={"content": "Combien de factures impayées ?"}).json()
    s = m["sources"][0]
    assert m["content"].startswith("Il y a 2 factures impayées") and s["kind"] == "sql" and s["cited"]
    assert s["rows"] == [["2"]] and s["columns"] == ["n"] and "LIMIT 200" in s["sql"]
    prompt = llm.seen[1][-1].content
    assert "n\n2" in prompt  # le modèle rédige à partir du résultat réel
    log = db.query(AuditLog).filter_by(action="data.query").one()
    assert log.detail["tables"] == ["factures"] and log.detail["rows"] == 1
    # l'employé : la table « factures » ne lui est même pas proposée, la requête est refusée avant exécution
    llm.seen.clear()
    cid2 = c.post("/api/v1/conversations", headers=h["employe"]).json()["id"]
    m = c.post(f"/api/v1/conversations/{cid2}/messages", headers=h["employe"], json={"content": "Combien de factures impayées ?", "data": "only"}).json()
    assert "refusée" in m["content"] and "factures" in m["content"] and not any(x.get("kind") == "sql" for x in m["sources"])
    assert "factures" not in llm.seen[0][0].content  # schéma montré au modèle = tables autorisées seulement
    assert db.query(AuditLog).filter_by(action="data.query_refused").count() == 1


@pytest.mark.parametrize("evil", ["SELECT iban FROM clients", "SELECT * FROM salaires", "DELETE FROM clients",
                                  "SELECT nom FROM clients; DROP TABLE clients", "SELECT sqlite_version()",
                                  "SELECT nom, sqlite_version() AS v FROM clients", "SELECT load_extension('x') FROM clients"])
def test_malicious_generated_sql_never_runs(sql, db, evil):
    c, h, llm, _ = sql
    create(c, h)
    llm.sql = evil
    cid = c.post("/api/v1/conversations", headers=h["direction"]).json()["id"]
    m = c.post(f"/api/v1/conversations/{cid}/messages", headers=h["direction"], json={"content": "Liste des clients", "data": "only"}).json()
    assert "refusée" in m["content"] and "FR76" not in str(m) and "8000" not in str(m) and not any(x.get("kind") == "sql" for x in m["sources"])
    con = sqlite3.connect(str(c.app.dependency_overrides[engine_factory]()(Conn.from_config(CONN), PWD).url.database))
    assert con.execute("select count(*) from clients").fetchone()[0] == 2  # rien de modifié
    con.close()


def test_auto_mode_and_external_provider(sql, db):
    c, h, llm, _ = sql
    create(c, h)
    cid = c.post("/api/v1/conversations", headers=h["compta"]).json()["id"]
    c.post(f"/api/v1/conversations/{cid}/messages", headers=h["compta"], json={"content": "Résume la procédure de maintenance"})
    assert not any("requête SQL SELECT" in m[0].content for m in llm.seen)  # question non chiffrée : pas de SQL
    llm.is_external = True  # fournisseur externe : la source n'est pas autorisée → ni schéma ni données envoyés
    llm.seen.clear()
    m = c.post(f"/api/v1/conversations/{cid}/messages", headers=h["compta"], json={"content": "Combien de factures ?", "data": "only"}).json()
    assert "aucune table" in m["content"] and not llm.seen
    c.post(f"/api/v1/conversations/{cid}/messages", headers=h["compta"], json={"content": "Combien de factures ?", "data": "off"})


def test_wrong_password_and_clean_errors(sql, db):
    c, h, _, _ = sql
    assert create(c, h, password="faux").status_code == 400
    e = clean_error(Exception("connection to postgresql://elysion_ro:S3cret@erp.local failed"))
    assert "S3cret" not in e and "***" in e


def test_update_tables_and_secret(sql, db):
    c, h, _, _ = sql
    sid = create(c, h).json()["id"]
    r = c.put(f"/api/v1/data-sources/{sid}/sql/tables", headers=h["direction"], json=[{**TABLES[0], "acl": ["role:compta"]}])
    assert r.status_code == 200 and [t["acl"] for t in r.json()["config"]["tables"]] == [["role:compta"]]
    assert c.get(f"/api/v1/data-sources/{sid}/sql/tables", headers=h["direction"]).json()["configured"][0]["alias"] == "clients"
    assert c.put(f"/api/v1/data-sources/{sid}/secret", headers=h["direction"], json={"client_secret": "nouveau-mdp"}).status_code == 204
    assert c.post(f"/api/v1/data-sources/{sid}/index", headers=h["direction"]).json()["status"] == "failed"


def test_helpers():
    assert wants_numbers("Combien de factures impayées en mars ?") and wants_numbers("Top 5 des clients par chiffre d'affaires")
    assert not wants_numbers("Résume le contrat Dupont")
    assert extract_sql("```sql\nSELECT 1 FROM t\n```") == "SELECT 1 FROM t" and extract_sql("NONE") is None
    assert extract_sql("Voici la requête : select nom from clients") == "select nom from clients"
    with pytest.raises(QueryRejected):
        check("select * from clients c join salaires s on s.id=c.id", {"clients": ["id"]}, "mssql")


def test_read_only_session_blocks_writes_even_if_guard_bypassed(base):
    from sqlalchemy import text
    from app.connectors.sql import read_only
    eng = create_engine(f"sqlite:///{base}")
    with eng.connect() as conn:
        read_only(conn)
        with pytest.raises(Exception, match="readonly|read-only|attempt to write"):
            conn.execute(text("DELETE FROM clients"))
