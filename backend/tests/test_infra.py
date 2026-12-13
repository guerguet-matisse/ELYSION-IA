"""Fichiers de déploiement : compose, Dockerfiles, scripts d'installation, sauvegarde."""
import datetime
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path
import pytest
import yaml
from cryptography import x509
from cryptography.fernet import Fernet
from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "infrastructure" / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


init_env, make_cert, backup, restore = script("init_env"), script("make_cert"), script("backup"), script("restore")
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def env_dict(text):
    return dict(l.split("=", 1) for l in text.splitlines() if l and not l.startswith("#"))


def test_compose_exposure_and_isolation():
    sv = COMPOSE["services"]
    assert [n for n, s in sv.items() if s.get("ports")] == ["web"]  # seul Nginx est joignable de l'extérieur
    assert sv["db"]["networks"] == ["internal"] and COMPOSE["networks"]["internal"] == {"internal": True}
    assert "edge" in sv["backend"]["networks"] and "ports" not in sv["backend"]
    ports = " ".join(sv["web"]["ports"])
    assert ":8080" in ports and ":8443" in ports


def test_compose_hardening_and_ordering():
    sv = COMPOSE["services"]
    for n in ("backend", "migrate", "web", "backup"):
        assert sv[n]["read_only"] is True and sv[n]["cap_drop"] == ["ALL"] and "no-new-privileges:true" in sv[n]["security_opt"], n
    assert sv["migrate"]["command"] == ["alembic", "upgrade", "head"] and sv["migrate"]["restart"] == "no"
    assert sv["backend"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert sv["backend"]["depends_on"]["db"]["condition"] == "service_healthy" and sv["web"]["depends_on"]["backend"]["condition"] == "service_healthy"
    assert "healthcheck" in sv["db"] and "healthcheck" in sv["web"]
    assert sv["backend"]["volumes"][0].endswith(":/data/docs:ro")
    assert sv["ollama"]["profiles"] == ["ollama"]
    env = sv["backend"]["environment"]
    assert env["ELYSION_ENV"] == "prod" and env["ELYSION_COOKIE_SECURE"] == "true" and env["ELYSION_TRUST_PROXY"] == "true"
    assert "@db:5432" in env["ELYSION_DATABASE_URL"] and json.loads(env["ELYSION_FS_ALLOWED_ROOTS"]) == ["/data/docs"]


def test_compose_has_no_hardcoded_secret_and_every_variable_is_generated():
    raw = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    gen = set(env_dict(init_env.build_env()))
    refs = set(re.findall(r"\$\{([A-Z_]+)", raw))
    assert refs <= gen, refs - gen
    assert not re.search(r"(?i)(password|secret|key)\s*[:=]\s*[\"']?[A-Za-z0-9]{8,}", raw.replace("${", ""))


def test_dockerfiles_and_ignore_files():
    be = (ROOT / "backend" / "Dockerfile").read_text()
    assert re.search(r"^USER app$", be, re.M) and "HEALTHCHECK" in be and "--workers" not in be
    web = (ROOT / "infrastructure/docker/web.Dockerfile").read_text()
    assert "nginx-unprivileged" in web and "npm ci" in web and "EXPOSE 8080 8443" in web
    assert {".env", "certs", "backups", ".venv", ".git"} <= set((ROOT / ".dockerignore").read_text().split())
    assert {".env", "tests"} <= set((ROOT / "backend/.dockerignore").read_text().split())
    gi = (ROOT / ".gitignore").read_text().split()
    assert {"certs/", "backups/", ".env"} <= set(gi)  # clé privée TLS et sauvegardes jamais versionnées


@pytest.mark.parametrize("mode", ["onprem", "hybrid"])
def test_generated_env_is_valid_for_the_container_settings(mode, monkeypatch):
    e = env_dict(init_env.build_env(mode))
    assert re.fullmatch(r"[A-Za-z0-9_-]{32}", e["ELYSION_DB_PASSWORD"])  # sûr dans une URL
    Fernet(e["ELYSION_VAULT_KEYS"].encode())
    assert len(e["ELYSION_SECRET_KEY"]) >= 48
    compose_only = {"ELYSION_DB_PASSWORD", "ELYSION_DOCS_DIR", "ELYSION_HTTP_PORT", "ELYSION_HTTPS_PORT",
                    "ELYSION_BACKUP_KEY", "ELYSION_BACKUP_DIR", "ELYSION_BACKUP_TIME", "ELYSION_BACKUP_KEEP", "ELYSION_TZ"}
    for k in set(e) - compose_only:  # aucune variable inconnue de l'application (fautes de frappe)
        assert k.removeprefix("ELYSION_").lower() in Settings.model_fields, k
    for k, v in {**e, **{k: str(v) for k, v in COMPOSE["services"]["backend"]["environment"].items()}}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("ELYSION_DATABASE_URL", "postgresql+psycopg://elysion:x@db:5432/elysion")
    s = Settings(); s.validate_deployment()  # la configuration du conteneur démarre bien
    assert s.env == "prod" and s.cookie_secure and s.deployment_mode == mode and not s.allow_external_ai
    assert ("# ELYSION_OPENAI_BASE_URL=" in init_env.build_env(mode)) == (mode == "hybrid")


def test_init_env_cli_never_overwrites_secrets(tmp_path):
    out = tmp_path / ".env"
    assert init_env.main(["--out", str(out)]) == 0
    first = out.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert init_env.main(["--out", str(out)]) == 1 and out.read_text() == first
    assert init_env.main(["--out", str(out), "--force", "--mode", "hybrid"]) == 0 and out.read_text() != first


def test_self_signed_certificate(tmp_path):
    from cryptography.hazmat.primitives import serialization
    assert make_cert.main(["--out", str(tmp_path), "--host", "elysion.corp.local", "--ip", "192.168.1.10"]) == 0
    cert = x509.load_pem_x509_certificate((tmp_path / "server.crt").read_bytes())
    key = serialization.load_pem_private_key((tmp_path / "server.key").read_bytes(), None)
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert {"localhost", "elysion.corp.local"} <= set(san.get_values_for_type(x509.DNSName))
    assert {"127.0.0.1", "192.168.1.10"} <= {str(i) for i in san.get_values_for_type(x509.IPAddress)}
    assert cert.public_key().public_numbers() == key.public_key().public_numbers()
    assert make_cert.main(["--out", str(tmp_path)]) == 1


FAKE_DUMP = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'PGDMP' + b'x' * 200)"]


def test_backup_rotation_and_no_partial_file(tmp_path):
    d = tmp_path / "b"
    names = [backup.run_backup(d, keep=3, exec_prefix=FAKE_DUMP, pg_args=[], now=datetime.datetime(2026, 12, 1, 10, i)).name for i in range(5)]
    assert sorted(p.name for p in d.glob("*.dump")) == names[-3:]
    fail = [sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(3)"]
    with pytest.raises(RuntimeError, match="boom"):
        backup.run_backup(d, keep=3, exec_prefix=fail, pg_args=[], now=datetime.datetime(2026, 12, 2))
    with pytest.raises(RuntimeError, match="invalide"):
        backup.run_backup(d, keep=3, exec_prefix=[sys.executable, "-c", "print('pas une sauvegarde')"], pg_args=[], now=datetime.datetime(2026, 12, 3))
    assert sorted(p.name for p in d.glob("*")) == names[-3:]  # un échec ne supprime rien et ne laisse rien


def test_restore_guards(tmp_path, capsys):
    junk = tmp_path / "x.dump"; junk.write_bytes(b"not a dump")
    with pytest.raises(RuntimeError, match="valide"):
        restore.run_restore(junk, stop=[], start=[])
    assert restore.main([str(junk)]) == 1 and "--yes" in capsys.readouterr().err
