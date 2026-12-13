"""Modes de déploiement et vérification d'installation."""
import subprocess
import sys
import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.deploy_check import run_checks
from app.models import DataSource, Tenant
from app.security.vault import Vault

GOOD = "aB3dE5gH7jK9mN1pQ3sU5wY7zC9eG1iK3mO5"
V1, V2 = Fernet.generate_key().decode(), Fernet.generate_key().decode()
TAGS = httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3-4b-elysion:latest"}, {"name": "bge-m3:latest"}]}))
DOWN = httpx.MockTransport(lambda r: httpx.Response(500))


def S(**kw):
    return Settings(**{"secret_key": GOOD, "ollama_chat_model": "qwen3-4b-elysion", **kw})


@pytest.mark.parametrize("kw,msg", [
    ({"deployment_mode": "cloud"}, "onprem"),
    ({"allow_external_ai": True}, "on-premise"),
    ({"ai_provider": "openai_compat"}, "on-premise"),
    ({"embedding_provider": "openai_compat"}, "on-premise"),
    ({"deployment_mode": "hybrid", "ai_provider": "openai_compat"}, "ALLOW_EXTERNAL_AI"),
    ({"env": "prod"}, "COOKIE_SECURE"),
    ({"env": "prod", "cookie_secure": True, "database_url": "sqlite:///x.db"}, "PostgreSQL"),
])
def test_invalid_deployments_refuse_to_start(kw, msg):
    with pytest.raises(RuntimeError, match=msg):
        S(**kw).validate_deployment()


@pytest.mark.parametrize("kw", [{}, {"deployment_mode": "hybrid"},
                                {"deployment_mode": "hybrid", "ai_provider": "openai_compat", "allow_external_ai": True},
                                {"env": "prod", "cookie_secure": True}])
def test_valid_deployments(kw):
    S(**kw).validate_deployment()
    assert S(**kw).cloud_allowed() == (kw.get("deployment_mode") == "hybrid")
    assert S(allow_cloud_connectors=True).cloud_allowed()


@pytest.fixture
def dburl(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from app.core import config
    url = f"sqlite:///{tmp_path / 'd.db'}"
    monkeypatch.setenv("ELYSION_DATABASE_URL", url); monkeypatch.setenv("ELYSION_SECRET_KEY", GOOD)
    config.get_settings.cache_clear()
    cfg = Config("alembic.ini"); cfg.set_main_option("script_location", "alembic")
    command.upgrade(cfg, "head")
    config.get_settings.cache_clear()
    return url


def chk(res):
    return {n: (l, m) for n, l, m in res}


def test_checks_healthy_dev_install(dburl):
    r = chk(run_checks(S(database_url=dburl), TAGS))
    assert r["mode"][0] == "OK" and "aucun fournisseur IA externe" in r["mode"][1]
    assert r["clé de signature"][0] == "OK" and r["migrations"][0] == "OK" and r["ollama"][0] == "OK"
    assert r["modèle de chat"][0] == "OK" and r["embeddings"][0] == "OK"
    assert r["production"][0] == "WARN" and r["base"][0] == "WARN" and r["entreprise"][0] == "WARN"
    assert not any(l == "FAIL" for l, _ in r.values())


def test_checks_detect_problems(dburl, tmp_path):
    bad = chk(run_checks(S(database_url=dburl, secret_key="court"), DOWN))
    assert bad["clé de signature"][0] == "FAIL" and bad["ollama"][0] == "FAIL"
    prod = chk(run_checks(S(database_url=dburl, env="prod", cookie_secure=True), TAGS))
    assert prod["mode"][0] == "FAIL" and prod["base"][0] == "FAIL" and "PostgreSQL" in prod["mode"][1]
    assert chk(run_checks(S(env="prod", cookie_secure=True, database_url="postgresql+psycopg://x:y@127.0.0.1:9/z"), TAGS))["base"][0] == "FAIL"
    assert chk(run_checks(S(database_url=f"sqlite:///{tmp_path / 'vide.db'}"), TAGS))["migrations"][0] == "FAIL"  # jamais migrée
    missing = httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "autre:latest"}]}))
    m = chk(run_checks(S(database_url=dburl), missing))
    assert m["modèle de chat"][0] == "FAIL" and m["embeddings"][0] == "WARN"
    assert chk(run_checks(S(database_url=dburl, env="prod", cookie_secure=True), TAGS))["proxy"][0] == "WARN"


def test_checks_vault_cloud_and_external_sources(dburl, tmp_path):
    eng = create_engine(dburl)
    with Session(eng) as db:
        t = Tenant(name="T"); db.add(t); db.flush()
        db.add(DataSource(tenant_id=t.id, name="Mails", kind="m365", config={"allow_external": True}, secret_ref=Vault([V1]).encrypt("s3cr3t-azure")))
        db.add(DataSource(tenant_id=t.id, name="Compta", kind="filesystem", config={"root": str(tmp_path / "absent")}))
        db.commit()
    r = chk(run_checks(S(database_url=dburl, vault_keys=V1), TAGS))
    assert r["coffre"][0] == "OK" and "inactive" in r["cloud"][1] and r["dossier"][0] == "WARN" and "entreprise" not in r
    assert r["envoi externe"][0] == "OK" and "inactif" in r["envoi externe"][1]
    assert chk(run_checks(S(database_url=dburl, vault_keys=V2), TAGS))["coffre"][0] == "FAIL"  # mauvaise clé détectée AVANT la panne
    assert chk(run_checks(S(database_url=dburl, vault_keys=""), TAGS))["coffre"][0] == "FAIL"
    h = chk(run_checks(S(database_url=dburl, vault_keys=V1, deployment_mode="hybrid", allow_external_ai=True), TAGS))
    assert "Microsoft" in h["cloud"][1] and h["envoi externe"][0] == "WARN"


def test_cli_exit_code(dburl):
    env = {"PATH": "/usr/bin:/bin", "ELYSION_SECRET_KEY": GOOD, "ELYSION_DATABASE_URL": dburl,
           "ELYSION_OLLAMA_URL": "http://127.0.0.1:9", "PYTHONPATH": ".", "NO_PROXY": "*"}
    r = subprocess.run([sys.executable, "-m", "app.deploy_check"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "injoignable" in r.stdout and "✘" in r.stdout
